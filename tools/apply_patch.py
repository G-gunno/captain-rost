import json
import py_compile
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
UPDATES_DIR = ROOT / "updates"
COMMIT_MSG_FILE = Path("/tmp/patch_commit_msg.txt")
SKIP_DIRS = {".git", "__pycache__", ".venv", "venv", "storage", "logs"}


def safe_path(rel_path: str) -> Path:
    target = (ROOT / rel_path).resolve()
    if not target.is_relative_to(ROOT):
        raise ValueError(f"Запрещённый путь вне репозитория: {rel_path}")
    return target


def apply_operation(op: dict, idx: int) -> None:
    action = op.get("action")
    rel_file = op.get("file", "")
    if not rel_file:
        raise ValueError(f"Операция #{idx}: не указано поле 'file'")

    target = safe_path(rel_file)

    if action == "write":
        content = op.get("content")
        if content is None:
            raise ValueError(f"Операция #{idx} ({rel_file}): отсутствует 'content'")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content.replace("\r\n", "\n"), encoding="utf-8")
        print(f"  [WRITE] {rel_file}", flush=True)

    elif action == "replace":
        if not target.exists():
            raise FileNotFoundError(f"Операция #{idx}: файл не найден: {rel_file}")
        old = op.get("old")
        new = op.get("new")
        if old is None or new is None:
            raise ValueError(f"Операция #{idx} ({rel_file}): нужны поля 'old' и 'new'")

        text = target.read_text(encoding="utf-8").replace("\r\n", "\n")
        old_norm = old.replace("\r\n", "\n")
        new_norm = new.replace("\r\n", "\n")

        count = text.count(old_norm)
        if count == 0:
            preview = old_norm[:120].replace("\n", "\\n")
            raise ValueError(f"Операция #{idx} ({rel_file}): фрагмент не найден -> '{preview}'")
        if count > 1 and not op.get("replace_all", False):
            raise ValueError(
                f"Операция #{idx} ({rel_file}): фрагмент найден {count} раз "
                "(уточните контекст или задайте replace_all: true)"
            )

        updated = text.replace(old_norm, new_norm) if op.get("replace_all") else text.replace(old_norm, new_norm, 1)
        target.write_text(updated, encoding="utf-8")
        print(f"  [REPLACE] {rel_file} ({count}x)", flush=True)

    elif action == "delete":
        if target.exists():
            target.unlink()
            print(f"  [DELETE] {rel_file}", flush=True)
        else:
            print(f"  [SKIP DELETE] {rel_file} (уже отсутствует)", flush=True)

    else:
        raise ValueError(f"Операция #{idx}: неизвестное действие '{action}'")


def validate_codebase() -> None:
    print("Проверка синтаксиса (py_compile)...", flush=True)
    py_files = [
        p for p in ROOT.rglob("*.py")
        if not any(part in SKIP_DIRS for part in p.relative_to(ROOT).parts)
    ]
    for py_file in py_files:
        py_compile.compile(str(py_file), doraise=True)
    print(f"  OK: проверено {len(py_files)} .py файлов", flush=True)

    if shutil.which("ruff"):
        print("Проверка на критические ошибки и неопределённые имена (ruff)...", flush=True)
        res = subprocess.run(
            ["ruff", "check", "--select", "E9,F821,F822,F823", "."],
            cwd=ROOT,
            capture_output=True,
            text=True,
        )
        if res.returncode != 0:
            if res.stdout:
                print(res.stdout, flush=True)
            if res.stderr:
                print(res.stderr, file=sys.stderr, flush=True)
            raise RuntimeError("Ruff обнаружил критические ошибки в коде!")
        print("  OK: критических ошибок и NameError нет", flush=True)


def main() -> int:
    if not UPDATES_DIR.exists():
        print("Папка updates/ отсутствует, применять нечего.", flush=True)
        return 0

    patch_files = sorted(UPDATES_DIR.glob("*.json"))
    if not patch_files:
        print("Новых файлов патчей в updates/*.json нет.", flush=True)
        return 0

    descriptions = []

    for patch_file in patch_files:
        print(f"Применение патча: {patch_file.name}", flush=True)
        data = json.loads(patch_file.read_text(encoding="utf-8"))
        desc = (data.get("description") or patch_file.stem).strip()
        descriptions.append(desc)

        ops = data.get("operations", [])
        if not isinstance(ops, list) or not ops:
            raise ValueError(f"{patch_file.name}: список 'operations' пуст")

        for idx, op in enumerate(ops, 1):
            apply_operation(op, idx)

    validate_codebase()

    for patch_file in patch_files:
        patch_file.unlink()
        print(f"Удалён обработанный патч: {patch_file.name}", flush=True)

    commit_msg = f"patch: {'; '.join(descriptions)}"
    COMMIT_MSG_FILE.write_text(commit_msg, encoding="utf-8")
    print(f"Готово! Сообщение коммита: {commit_msg}", flush=True)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:
        print(f"❌ ОШИБКА ПАТЧА: {exc}", file=sys.stderr, flush=True)
        sys.exit(1)
