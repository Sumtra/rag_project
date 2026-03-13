"""Environment check for the RAG project."""

from __future__ import annotations

import importlib.util
import json
import platform
import sys
from datetime import datetime
from pathlib import Path


def check_module(module_name: str) -> dict[str, str | bool]:
    spec = importlib.util.find_spec(module_name)
    return {
        "module": module_name,
        "available": spec is not None,
        "origin": getattr(spec, "origin", None) if spec else None,
    }


def check_local_langchain(project_root: Path) -> dict[str, str | bool]:
    libs_root = project_root / "repo_raw" / "langchain" / "libs"
    langchain_v1_lib = libs_root / "langchain_v1"
    core_lib = libs_root / "core"

    result: dict[str, str | bool] = {
        "source_path_exists": langchain_v1_lib.exists() and core_lib.exists(),
        "import_ok": False,
        "error": "",
    }

    if not result["source_path_exists"]:
        result["error"] = f"missing path(s): {langchain_v1_lib}, {core_lib}"
        return result

    sys.path.insert(0, str(core_lib))
    sys.path.insert(0, str(langchain_v1_lib))
    try:
        import langchain  # type: ignore
        import langchain_core  # type: ignore

        _ = langchain.__file__
        _ = langchain_core.__file__
        result["import_ok"] = True
    except Exception as exc:  # pragma: no cover - runtime diagnostic path
        result["error"] = repr(exc)
    finally:
        if sys.path and sys.path[0] == str(langchain_v1_lib):
            sys.path.pop(0)
        if sys.path and sys.path[0] == str(core_lib):
            sys.path.pop(0)

    return result


def main() -> None:
    project_root = Path(__file__).resolve().parents[1]
    report_path = project_root / "experiments" / "baseline" / "env_report_rag.json"
    report_path.parent.mkdir(parents=True, exist_ok=True)

    modules = [
        "langchain",
        "langchain_core",
        "langchain_text_splitters",
        "faiss",
        "chromadb",
        "sentence_transformers",
        "streamlit",
        "pypdf",
    ]
    module_checks = [check_module(name) for name in modules]
    local_langchain = check_local_langchain(project_root)

    report = {
        "timestamp": datetime.now().isoformat(timespec="seconds"),
        "python_executable": sys.executable,
        "python_version": sys.version.replace("\n", " "),
        "platform": platform.platform(),
        "module_checks": module_checks,
        "local_langchain": local_langchain,
    }
    report_path.write_text(
        json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8"
    )

    print("RAG environment check summary")
    print(f"- report: {report_path}")
    for item in module_checks:
        status = "OK" if item["available"] else "MISSING"
        print(f"- {item['module']}: {status}")
    print(
        "- local langchain source import: "
        + ("OK" if local_langchain["import_ok"] else "FAILED")
    )
    if local_langchain.get("error"):
        print(f"- local langchain error: {local_langchain['error']}")


if __name__ == "__main__":
    main()

