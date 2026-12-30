import { useState } from "react";

function CopyButton({ value, label = "Copy", compact = false }) {
  const [copied, setCopied] = useState(false);

  async function handleCopy(event) {
    event.stopPropagation();
    if (!value) return;
    try {
      if (navigator.clipboard && navigator.clipboard.writeText) {
        await navigator.clipboard.writeText(String(value));
      } else {
        const textarea = document.createElement("textarea");
        textarea.value = String(value);
        textarea.setAttribute("readonly", "");
        textarea.style.position = "absolute";
        textarea.style.left = "-9999px";
        document.body.appendChild(textarea);
        textarea.select();
        document.execCommand("copy");
        document.body.removeChild(textarea);
      }
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1500);
    } catch {
      setCopied(false);
    }
  }

  return (
    <button
      type="button"
      className={`copy-btn ${compact ? "copy-btn-compact" : ""} ${copied ? "copied" : ""}`}
      onClick={handleCopy}
      title={copied ? "Copied!" : `Copy ${value}`}
      aria-label={`Copy ${value}`}
    >
      {copied ? "Copied" : label}
    </button>
  );
}

export default CopyButton;
