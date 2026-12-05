from ast import Module
import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "src" / "timetabler"


def _python_files() -> list[Path]:
    return sorted(ROOT.rglob("*.py"))


def _with_parents(tree: Module) -> None:
    for node in ast.walk(tree):
        for child in ast.iter_child_nodes(node):
            child.parent = node


def _imports(tree: Module):
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            yield node, [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            yield node, [node.module or ""]


def test_src_has_only_module_level_imports() -> None:
    offenders = []
    for path in _python_files():
        tree = ast.parse(path.read_text())
        _with_parents(tree)
        for node, _ in _imports(tree):
            if not isinstance(getattr(node, "parent", None), ast.Module):
                offenders.append(f"{path.relative_to(ROOT)}:{node.lineno}")
    assert offenders == []


def test_layer_boundaries_are_not_imported_inward() -> None:
    offenders = []
    for path in _python_files():
        rel = path.relative_to(ROOT)
        tree = ast.parse(path.read_text())
        for node, modules in _imports(tree):
            for module in modules:
                if rel.parts[0] == "domain" and module.startswith((
                    "timetabler.application",
                    "timetabler.infrastructure",
                    "timetabler.presentation",
                    "timetabler.bootstrap",
                )):
                    offenders.append(f"{rel}:{node.lineno} domain imports {module}")
                if rel.parts[0] == "application" and (
                    module.startswith("timetabler.presentation")
                    or module.startswith("timetabler.bootstrap")
                    or module.startswith("timetabler.infrastructure")
                    or module.startswith("aiogram")
                    or module.startswith("sqlalchemy")
                    or module.startswith("dishka")
                ):
                    offenders.append(f"{rel}:{node.lineno} application imports {module}")
                if rel.parts[0] == "infrastructure" and module.startswith((
                    "timetabler.presentation",
                    "timetabler.bootstrap",
                )):
                    offenders.append(f"{rel}:{node.lineno} infrastructure imports {module}")
                if rel.parts[0] == "presentation" and module.startswith(
                    "timetabler.infrastructure"
                ):
                    offenders.append(f"{rel}:{node.lineno} presentation imports {module}")
                if rel.parts[0] not in {"bootstrap", "__main__.py"} and module.startswith(
                    "timetabler.bootstrap"
                ):
                    offenders.append(f"{rel}:{node.lineno} imports bootstrap")
    assert offenders == []


def test_dialog_state_modules_do_not_import_each_other() -> None:
    forbidden = []
    for name in ("menu.py", "group_setup.py"):
        path = ROOT / "presentation" / "user_dialogs" / name
        tree = ast.parse(path.read_text())
        for node, modules in _imports(tree):
            for module in modules:
                if module in {
                    "timetabler.presentation.user_dialogs.menu",
                    "timetabler.presentation.user_dialogs.group_setup",
                }:
                    forbidden.append(f"{name}:{node.lineno} imports {module}")
    assert forbidden == []


def test_middlewares_do_not_use_update_scope_container() -> None:
    offenders = []
    for path in (ROOT / "presentation" / "middlewares").glob("*.py"):
        text = path.read_text()
        if 'data["dishka_container"]' in text or "data['dishka_container']" in text:
            offenders.append(str(path.relative_to(ROOT)))
    assert offenders == []


def test_application_does_not_contain_telegram_html_copy() -> None:
    offenders = []
    markers = ("<b>", "</b>", "<code>", "</code>", "<i>", "</i>")
    for path in (ROOT / "application").rglob("*.py"):
        text = path.read_text()
        if any(marker in text for marker in markers):
            offenders.append(str(path.relative_to(ROOT)))
    assert offenders == []


def test_dishka_injected_dialog_handlers_keep_inject_decorator() -> None:
    offenders = []
    for folder in (
        ROOT / "presentation" / "admin_dialogs",
        ROOT / "presentation" / "user_dialogs",
    ):
        for path in folder.glob("*.py"):
            tree = ast.parse(path.read_text())
            for node in tree.body:
                if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    continue
                annotations = [
                    ast.unparse(arg.annotation or "")
                    for arg in [*node.args.args, *node.args.kwonlyargs]
                ]
                needs_inject = any("FromDishka" in ann for ann in annotations)
                has_inject = any(ast.unparse(d) == "inject" for d in node.decorator_list)
                if needs_inject and not has_inject:
                    offenders.append(f"{path.relative_to(ROOT)}:{node.name}")
    assert offenders == []
