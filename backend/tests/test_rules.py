from pathlib import Path
import ast
import uuid

import pytest

from app.services import rules as rules_module
from app.services.rules import (
    MAX_CONDITION_DEPTH,
    RuleEvaluationError,
    evaluate_and_audit_rules,
    evaluate_condition,
    evaluate_condition_with_trace,
    evaluate_rules,
)

SAMPLE_DATA = {
    "amount": 1500,
    "currency": "USD",
    "country": "IN",
    "priority": True,
    "note": "Urgent invoice approval",
    "tags": ["finance", "vip"],
    "customer": {
        "tier": "gold",
        "risk_score": 0.25,
        "meta": None,
    },
    "items": [
        {"sku": "A1", "price": 500},
        {"sku": "B2", "price": 1000},
    ],
}


@pytest.mark.parametrize(
    ("condition", "expected"),
    [
        ({"field": "amount", "op": "eq", "value": 1500}, True),
        ({"field": "amount", "op": "eq", "value": 999}, False),
        ({"field": "amount", "op": "ne", "value": 999}, True),
        ({"field": "amount", "op": "gt", "value": 1000}, True),
        ({"field": "amount", "op": "gt", "value": 1500}, False),
        ({"field": "amount", "op": "gte", "value": 1500}, True),
        ({"field": "amount", "op": "lt", "value": 2000}, True),
        ({"field": "amount", "op": "lte", "value": 1500}, True),
        ({"field": "customer.risk_score", "op": "lt", "value": 0.5}, True),
        ({"field": "country", "op": "in", "value": ["US", "IN", "UK"]}, True),
        ({"field": "country", "op": "not_in", "value": ["US", "CA"]}, True),
        ({"field": "country", "op": "in", "value": ["US", "CA"]}, False),
        ({"field": "note", "op": "contains", "value": "invoice"}, True),
        ({"field": "tags", "op": "contains", "value": "vip"}, True),
        ({"field": "customer", "op": "contains", "value": "tier"}, True),
        ({"field": "note", "op": "starts_with", "value": "Urgent"}, True),
        ({"field": "note", "op": "ends_with", "value": "approval"}, True),
        ({"field": "customer.tier", "op": "exists"}, True),
        ({"field": "customer.meta", "op": "exists", "value": True}, True),
        ({"field": "customer.meta", "op": "eq", "value": None}, True),
        ({"field": "customer.missing", "op": "exists", "value": False}, True),
        ({"field": "customer.missing", "op": "exists", "value": True}, False),
        ({"field": "customer.missing", "op": "eq", "value": None}, False),
        ({"field": "items.0.price", "op": "eq", "value": 500}, True),
        ({"field": "items.1.sku", "op": "eq", "value": "B2"}, True),
        ({"field": "items.5.sku", "op": "exists", "value": False}, True),
    ],
)
def test_comparison_operators(condition, expected):
    assert evaluate_condition(condition, SAMPLE_DATA) is expected


def test_bool_and_number_type_safety():
    data = {"flag": True, "count": 1, "nothing": None, "text": "10"}

    assert evaluate_condition({"field": "flag", "op": "eq", "value": 1}, data) is False
    assert evaluate_condition({"field": "count", "op": "eq", "value": True}, data) is False
    assert evaluate_condition({"field": "flag", "op": "gt", "value": 0}, data) is False
    assert evaluate_condition({"field": "count", "op": "in", "value": [True, False]}, data) is False
    assert evaluate_condition({"field": "nothing", "op": "gt", "value": 0}, data) is False
    assert evaluate_condition({"field": "text", "op": "gt", "value": 5}, data) is False


def test_combinators_all_any_not():
    tree = {
        "all": [
            {"field": "amount", "op": "gte", "value": 1000},
            {
                "any": [
                    {"field": "customer.tier", "op": "eq", "value": "platinum"},
                    {"field": "tags", "op": "contains", "value": "vip"},
                ]
            },
            {
                "not": {
                    "field": "country",
                    "op": "in",
                    "value": ["XX", "YY"],
                }
            },
        ]
    }
    matched, trace = evaluate_condition_with_trace(tree, SAMPLE_DATA)
    assert matched is True
    assert len(trace) == 4
    assert evaluate_condition({"all": []}, SAMPLE_DATA) is True
    assert evaluate_condition({"any": []}, SAMPLE_DATA) is False
    assert evaluate_condition({"not": {"field": "amount", "op": "gt", "value": 1000}}, SAMPLE_DATA) is False


def test_trace_captures_all_children_without_short_circuit():
    tree = {
        "all": [
            {"field": "amount", "op": "lt", "value": 100},
            {"field": "currency", "op": "eq", "value": "USD"},
        ]
    }
    matched, trace = evaluate_condition_with_trace(tree, SAMPLE_DATA)
    assert matched is False
    assert len(trace) == 2
    assert trace[0]["matched"] is False
    assert trace[1]["matched"] is True


@pytest.mark.parametrize(
    "bad_condition",
    [
        "not-a-dict",
        {},
        {"field": "amount", "op": "unknown_op", "value": 10},
        {"field": "", "op": "eq", "value": 10},
        {"field": "amount", "op": "eq"},
        {"all": "not-a-list"},
        {"any": {"field": "amount", "op": "eq", "value": 1}},
        {"all": [], "any": []},
        {"all": [], "extra": 1},
        {"field": "customer.tier", "op": "exists", "value": "yes"},
    ],
)
def test_invalid_condition_trees_raise(bad_condition):
    with pytest.raises(RuleEvaluationError):
        evaluate_condition(bad_condition, SAMPLE_DATA)


def test_max_depth_guard():
    node = {"field": "amount", "op": "eq", "value": 1500}
    for _ in range(MAX_CONDITION_DEPTH + 1):
        node = {"not": node}

    with pytest.raises(RuleEvaluationError, match="maximum depth"):
        evaluate_condition(node, SAMPLE_DATA)


def test_evaluate_rules_and_audit_recording():
    run_id = uuid.uuid4()
    recorded = []

    def fake_audit(db, **kwargs):
        recorded.append(kwargs)

    rule_defs = [
        {
            "name": "high_value_order",
            "condition": {"field": "amount", "op": "gte", "value": 1000},
        },
        {
            "name": "us_only",
            "condition": {"field": "country", "op": "eq", "value": "US"},
        },
    ]

    results = evaluate_and_audit_rules(
        db=object(),
        entity_type="run",
        entity_id=run_id,
        rules=rule_defs,
        data=SAMPLE_DATA,
        actor="celery_worker",
        extra_details={"scope": "workflow"},
        audit_fn=fake_audit,
    )

    assert [r["matched"] for r in results] == [True, False]
    assert len(recorded) == 2
    assert recorded[0]["action"] == "rule.evaluated"
    assert recorded[0]["entity_type"] == "run"
    assert recorded[0]["entity_id"] == run_id
    assert recorded[0]["details"]["rule_name"] == "high_value_order"
    assert recorded[0]["details"]["matched"] is True
    assert recorded[0]["details"]["scope"] == "workflow"
    assert recorded[1]["details"]["rule_name"] == "us_only"
    assert recorded[1]["details"]["matched"] is False


def test_evaluate_rules_rejects_invalid_rule_list():
    with pytest.raises(RuleEvaluationError):
        evaluate_rules("not-a-list", SAMPLE_DATA)
    with pytest.raises(RuleEvaluationError):
        evaluate_rules([{"name": "missing_condition"}], SAMPLE_DATA)


def test_rule_engine_does_not_use_eval_or_exec():
    source = Path(rules_module.__file__).read_text(encoding="utf-8")
    tree = ast.parse(source)
    forbidden = {"eval", "exec", "compile", "__import__"}

    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            assert node.func.id not in forbidden
