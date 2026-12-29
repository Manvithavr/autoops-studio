from collections.abc import Callable
from typing import Any
import uuid

MAX_CONDITION_DEPTH = 32
_COMBINATORS = ("all", "any", "not")
_OPERATORS = frozenset(
    {
        "eq",
        "ne",
        "gt",
        "gte",
        "lt",
        "lte",
        "in",
        "not_in",
        "contains",
        "starts_with",
        "ends_with",
        "exists",
    }
)
_ORDERING_OPERATORS = frozenset({"gt", "gte", "lt", "lte"})
_MISSING = object()


class RuleEvaluationError(ValueError):
    """Raised when a JSON condition tree or rule definition is invalid."""


def _resolve_field(data: dict[str, Any], field_path: str) -> Any:
    """Resolve a dotted field path against nested dicts/lists safely."""
    current: Any = data
    for segment in field_path.split("."):
        if isinstance(current, dict):
            if segment not in current:
                return _MISSING
            current = current[segment]
        elif isinstance(current, list):
            if not segment.isdigit():
                return _MISSING
            index = int(segment)
            if index < 0 or index >= len(current):
                return _MISSING
            current = current[index]
        else:
            return _MISSING
    return current


def _strict_eq(left: Any, right: Any) -> bool:
    if isinstance(left, bool) != isinstance(right, bool):
        return False
    return bool(left == right)


def _is_comparable_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _compare_ordering(op: str, actual: Any, expected: Any) -> bool:
    if isinstance(actual, bool) or isinstance(expected, bool):
        return False
    if actual is None or expected is None:
        return False
    if _is_comparable_number(actual) and _is_comparable_number(expected):
        pass
    elif type(actual) is not type(expected):
        return False
    elif not isinstance(actual, str):
        return False

    if op == "gt":
        return bool(actual > expected)
    if op == "gte":
        return bool(actual >= expected)
    if op == "lt":
        return bool(actual < expected)
    return bool(actual <= expected)


def _evaluate_comparison(op: str, actual: Any, expected: Any, has_value: bool) -> bool:
    if op == "exists":
        want_exists = True if not has_value else expected
        if not isinstance(want_exists, bool):
            raise RuleEvaluationError("The 'exists' operator requires a boolean 'value'.")
        return (actual is not _MISSING) is want_exists

    if actual is _MISSING:
        return False

    if op == "eq":
        return _strict_eq(actual, expected)
    if op == "ne":
        return not _strict_eq(actual, expected)
    if op in _ORDERING_OPERATORS:
        return _compare_ordering(op, actual, expected)
    if op == "in":
        if isinstance(expected, str):
            return isinstance(actual, str) and actual in expected
        if isinstance(expected, (list, tuple, set)):
            return any(_strict_eq(actual, item) for item in expected)
        return False
    if op == "not_in":
        if isinstance(expected, str):
            return isinstance(actual, str) and actual not in expected
        if isinstance(expected, (list, tuple, set)):
            return not any(_strict_eq(actual, item) for item in expected)
        return False
    if op == "contains":
        if isinstance(actual, str):
            return isinstance(expected, str) and expected in actual
        if isinstance(actual, (list, tuple, set)):
            return any(_strict_eq(item, expected) for item in actual)
        if isinstance(actual, dict):
            return isinstance(expected, str) and expected in actual
        return False
    if op == "starts_with":
        return (
            isinstance(actual, str)
            and isinstance(expected, str)
            and actual.startswith(expected)
        )
    if op == "ends_with":
        return (
            isinstance(actual, str)
            and isinstance(expected, str)
            and actual.endswith(expected)
        )

    raise RuleEvaluationError(f"Unsupported comparison operator: {op!r}.")


def _eval_node(
    node: Any,
    data: dict[str, Any],
    trace: list[dict[str, Any]],
    depth: int,
) -> bool:
    if depth > MAX_CONDITION_DEPTH:
        raise RuleEvaluationError(
            f"Condition tree exceeds maximum depth of {MAX_CONDITION_DEPTH}."
        )
    if not isinstance(node, dict):
        raise RuleEvaluationError("Each condition node must be a JSON object.")

    present_combinators = [key for key in _COMBINATORS if key in node]
    if len(present_combinators) > 1:
        raise RuleEvaluationError(
            f"Condition node cannot combine multiple logical operators: {present_combinators}."
        )

    if present_combinators:
        combinator = present_combinators[0]
        if len(node) != 1:
            raise RuleEvaluationError(
                f"Logical operator '{combinator}' must be the only key in its node."
            )
        if combinator == "all":
            children = node["all"]
            if not isinstance(children, list):
                raise RuleEvaluationError("Operator 'all' expects a list of conditions.")
            results = [_eval_node(child, data, trace, depth + 1) for child in children]
            return all(results)
        if combinator == "any":
            children = node["any"]
            if not isinstance(children, list):
                raise RuleEvaluationError("Operator 'any' expects a list of conditions.")
            results = [_eval_node(child, data, trace, depth + 1) for child in children]
            return any(results)
        # combinator == "not"
        return not _eval_node(node["not"], data, trace, depth + 1)

    field = node.get("field")
    op = node.get("op")
    if not isinstance(field, str) or not field.strip():
        raise RuleEvaluationError("Comparison node requires a non-empty string 'field'.")
    if not isinstance(op, str) or op not in _OPERATORS:
        raise RuleEvaluationError(f"Unsupported or missing comparison operator: {op!r}.")

    has_value = "value" in node
    expected = node.get("value")
    if op != "exists" and not has_value:
        raise RuleEvaluationError(f"Operator '{op}' requires a 'value' key.")

    actual = _resolve_field(data, field)
    matched = _evaluate_comparison(op, actual, expected, has_value)
    trace.append(
        {
            "field": field,
            "op": op,
            "expected": expected if has_value else True,
            "actual": None if actual is _MISSING else actual,
            "exists": actual is not _MISSING,
            "matched": matched,
        }
    )
    return matched


def evaluate_condition_with_trace(
    condition: dict[str, Any],
    data: dict[str, Any],
) -> tuple[bool, list[dict[str, Any]]]:
    """Evaluate a JSON condition tree against data and return (matched, trace)."""
    if not isinstance(data, dict):
        raise RuleEvaluationError("Rule input data must be a JSON object.")
    trace: list[dict[str, Any]] = []
    matched = _eval_node(condition, data, trace, depth=0)
    return matched, trace


def evaluate_condition(condition: dict[str, Any], data: dict[str, Any]) -> bool:
    """Evaluate a JSON condition tree against data without using eval()."""
    matched, _ = evaluate_condition_with_trace(condition, data)
    return matched


def evaluate_rules(
    rules: list[dict[str, Any]],
    data: dict[str, Any],
) -> list[dict[str, Any]]:
    if not isinstance(rules, list):
        raise RuleEvaluationError("Rules must be a list of rule objects.")

    results: list[dict[str, Any]] = []
    for idx, rule in enumerate(rules):
        if not isinstance(rule, dict):
            raise RuleEvaluationError(f"Rule at index {idx} must be an object.")
        if "condition" not in rule or not isinstance(rule["condition"], dict):
            raise RuleEvaluationError(
                f"Rule at index {idx} requires a JSON object 'condition'."
            )
        rule_name = str(rule.get("name") or f"rule_{idx}")
        matched, trace = evaluate_condition_with_trace(rule["condition"], data)
        results.append(
            {
                "rule_name": rule_name,
                "matched": matched,
                "condition": rule["condition"],
                "trace": trace,
            }
        )
    return results


def evaluate_and_audit_rules(
    db: Any,
    *,
    entity_type: str,
    entity_id: uuid.UUID | None,
    rules: list[dict[str, Any]],
    data: dict[str, Any],
    actor: str = "celery_worker",
    extra_details: dict[str, Any] | None = None,
    audit_fn: Callable[..., Any] | None = None,
) -> list[dict[str, Any]]:
    """Evaluate rules and record each rule's result in the hash-chained audit log."""
    if audit_fn is None:
        from app.services.audit import append_audit_log

        audit_fn = append_audit_log

    results = evaluate_rules(rules, data)
    for result in results:
        details: dict[str, Any] = {
            "rule_name": result["rule_name"],
            "matched": result["matched"],
            "condition": result["condition"],
            "trace": result["trace"],
        }
        if extra_details:
            details.update(extra_details)
        audit_fn(
            db,
            entity_type=entity_type,
            entity_id=entity_id,
            action="rule.evaluated",
            actor=actor,
            details=details,
        )
    return results
