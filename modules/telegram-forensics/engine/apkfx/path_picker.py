"""受限服务器目录选择接口。

用于 TG 案件保存路径选择。只允许在项目配置的白名单根目录内浏览/创建目录，
避免前端拿到任意服务器路径读写能力。
"""
from __future__ import annotations

import os
import re

from fastapi import APIRouter, Form, HTTPException


ROOT = os.environ["PACKAGETRACE_TG_DATA"]
WORK = os.path.join(ROOT, "work")
SAMPLES = os.path.join(ROOT, "samples")
REPORTS = os.path.join(ROOT, "reports")

router = APIRouter()


def picker_roots() -> list[tuple[str, str]]:
    roots = [
        ("工作目录", WORK),
        ("样本目录", SAMPLES),
        ("报告目录", REPORTS),
    ]
    extra = os.environ.get("PACKAGETRACE_TG_PICKER_ROOTS", "")
    for item in [x.strip() for x in extra.split(",") if x.strip()]:
        roots.append((os.path.basename(item.rstrip(os.sep)) or item, item))
    out: list[tuple[str, str]] = []
    seen: set[str] = set()
    for label, path in roots:
        ap = os.path.realpath(os.path.expanduser(path))
        if ap in seen:
            continue
        seen.add(ap)
        os.makedirs(ap, exist_ok=True)
        out.append((label, ap))
    return out


def resolve_picker_path(path: str = "") -> tuple[str, list[tuple[str, str]]]:
    roots = picker_roots()
    target = os.path.realpath(os.path.expanduser(path.strip())) if path else roots[0][1]
    for _label, root in roots:
        try:
            if os.path.commonpath([target, root]) == root:
                return target, roots
        except ValueError:
            continue
    raise HTTPException(status_code=400, detail="路径不在允许选择范围内")


@router.get("/api/path-picker")
def path_picker(path: str = ""):
    """受限列出服务器目录，供保存路径选择。"""
    target, roots = resolve_picker_path(path)
    if not os.path.isdir(target):
        raise HTTPException(status_code=404, detail="目录不存在")
    dirs = []
    try:
        names = sorted(os.listdir(target), key=lambda x: x.lower())
    except OSError as exc:
        raise HTTPException(status_code=400, detail=f"无法读取目录: {exc}") from exc
    for name in names:
        if name.startswith("."):
            continue
        p = os.path.join(target, name)
        if os.path.isdir(p) and not os.path.islink(p):
            dirs.append({"name": name, "path": p})
    parent = ""
    for _label, root in roots:
        try:
            if os.path.commonpath([target, root]) == root and target != root:
                parent = os.path.dirname(target)
                break
        except ValueError:
            pass
    return {
        "current": target,
        "parent": parent,
        "roots": [{"label": label, "path": root} for label, root in roots],
        "dirs": dirs,
    }


@router.post("/api/path-picker/mkdir")
def path_picker_mkdir(path: str = Form(...), name: str = Form(...)):
    """在允许范围内创建一个子目录。"""
    target, _roots = resolve_picker_path(path)
    clean = name.strip()
    if (not clean or clean in {".", ".."} or re.search(r'[<>:"/\\|?*\x00-\x1f]', clean)
            or clean.endswith((".", " ")) or clean.split(".")[0].upper() in
            {"CON", "PRN", "AUX", "NUL", *{f"COM{i}" for i in range(1,10)}, *{f"LPT{i}" for i in range(1,10)}}):
        raise HTTPException(status_code=400, detail="目录名非法")
    new_path = os.path.abspath(os.path.join(target, clean))
    resolve_picker_path(new_path)
    os.makedirs(new_path, exist_ok=True)
    return path_picker(new_path)
