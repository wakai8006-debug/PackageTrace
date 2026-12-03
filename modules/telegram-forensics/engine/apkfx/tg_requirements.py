"""Telegram forensics requirement matrix.

This module is intentionally code-backed instead of only documentation-backed:
the UI and regression tests can consume the same requirement IDs that the
design document uses, keeping product planning and implementation status aligned.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from typing import Any


TG_REQUIREMENTS: list[dict[str, Any]] = [
    # M0 case / evidence intake
    {"id": "TG-M0-01", "module": "案件与检材", "priority": "P0", "status": "partial", "title": "账号绑定 case_id / account_id", "summary": "账号空间落到 cases/<case_id>/accounts/<account_id>。"},
    {"id": "TG-M0-02", "module": "案件与检材", "priority": "P0", "status": "partial", "title": "检材来源与原件保全", "summary": "导入原件进入 intake/，记录 SHA256、size、auth_key_sha256；操作者/审批待补。"},
    {"id": "TG-M0-03", "module": "案件与检材", "priority": "P0", "status": "planned", "title": "操作者、审批号、授权说明", "summary": "高敏接管动作需要绑定操作者和授权依据。"},
    {"id": "TG-M0-04", "module": "案件与检材", "priority": "P0", "status": "done", "title": "撤销凭据不删除证据", "summary": "revoke 只移除 session，保留 acquisitions。"},

    # M1 takeover
    {"id": "TG-M1-01", "module": "入账与接管", "priority": "P0", "status": "done", "title": "auth_key 直接导入", "summary": "导入 256 字节 auth_key 构造 Telethon session。"},
    {"id": "TG-M1-02", "module": "入账与接管", "priority": "P0", "status": "done", "title": "tgnet.dat / backup 导入", "summary": "解析候选密钥并保全原始文件。"},
    {"id": "TG-M1-03", "module": "入账与接管", "priority": "P0", "status": "done", "title": "QR 登录接管", "summary": "新账号可直接创建空间并生成二维码。"},
    {"id": "TG-M1-04", "module": "入账与接管", "priority": "P0", "status": "done", "title": "手机号验证码 / 2FA 登录", "summary": "支持 send_code/sign_in/password。"},
    {"id": "TG-M1-05", "module": "入账与接管", "priority": "P1", "status": "partial", "title": "Frida 内存密钥 dump", "summary": "已有扫描器，需更多 fork 适配。"},
    {"id": "TG-M1-06", "module": "入账与接管", "priority": "P2", "status": "planned", "title": "Fork 适配策略库", "summary": "沉淀不同 Telegram fork 的密钥存储和反调试处理。"},

    # M2 acquisition
    {"id": "TG-M2-01", "module": "采集与封存", "priority": "P0", "status": "done", "title": "字段选择提取", "summary": "profile/contacts/dialogs/messages/media/full entity/profile photos 可选。"},
    {"id": "TG-M2-02", "module": "采集与封存", "priority": "P0", "status": "done", "title": "范围选择与参数校验", "summary": "dialog_ids/min_id/date/limit/media_cap/media_types 有范围校验。"},
    {"id": "TG-M2-03", "module": "采集与封存", "priority": "P0", "status": "done", "title": "取消/异常 partial 封存", "summary": "取消和异常也生成 result/view/manifest/signature。"},
    {"id": "TG-M2-04", "module": "采集与封存", "priority": "P0", "status": "done", "title": "任务重启恢复", "summary": "后端重启后磁盘残留的 running/queued job 确定性标记 stale/error，允许重新采集。"},
    {"id": "TG-M2-05", "module": "采集与封存", "priority": "P0", "status": "done", "title": "同账号采集锁", "summary": "同一 account_id 同时只允许一个活跃采集，重复请求返回现有 job。"},
    {"id": "TG-M2-06", "module": "采集与封存", "priority": "P2", "status": "planned", "title": "增量游标与定时采集", "summary": "授权场景下定时拉取新增消息并保留审计。"},
    {"id": "TG-M2-07", "module": "采集与封存", "priority": "P1", "status": "done", "title": "实体完整资料与头像历史", "summary": "当前账号及所选会话按实体类型采集 FullUser/FullChat/FullChannel；头像历史逐文件计算完整 SHA256，失败形成缺口记录。"},
    {"id": "TG-M2-08", "module": "采集与封存", "priority": "P1", "status": "done", "title": "扩展消息证据面", "summary": "固定论坛 Topic/楼层、引用目标、相册 grouped_id 关系及语音/视频/贴纸详细属性；相册边界保持 unknown。"},
    {"id": "TG-M2-09", "module": "采集与封存", "priority": "P0", "status": "done", "title": "权限型群数据", "summary": "管理日志、入群申请、邀请链接/使用人、成员管理状态、群通话和定时消息均有独立开关及权限错误状态。"},
    {"id": "TG-M2-10", "module": "采集与封存", "priority": "P0", "status": "done", "title": "草稿与会话组织关系", "summary": "草稿箱与文件夹/归档/置顶关系独立采集；文件夹投影不旁带 Dialog 草稿字段。"},

    # M3 evidence sealing
    {"id": "TG-M3-01", "module": "证据固定", "priority": "P0", "status": "done", "title": "批次封存文件集", "summary": "request/result/view/manifest/signature/hash list。"},
    {"id": "TG-M3-02", "module": "证据固定", "priority": "P0", "status": "done", "title": "单批次 ZIP 导出", "summary": "导出 acquisition 原始封存目录。"},
    {"id": "TG-M3-03", "module": "证据固定", "priority": "P0", "status": "done", "title": "账号级 ZIP 导出", "summary": "账号级导出包含所有 acquisition 原始目录。"},
    {"id": "TG-M3-04", "module": "证据固定", "priority": "P0", "status": "planned", "title": "一键 verify acquisition/export", "summary": "复算 hash list、manifest、signature。"},
    {"id": "TG-M3-05", "module": "证据固定", "priority": "P0", "status": "planned", "title": "append-only 操作审计", "summary": "登录、连接、提取、取消、导出、撤销都写 audit.jsonl。"},
    {"id": "TG-M3-06", "module": "证据固定", "priority": "P1", "status": "planned", "title": "seal/verify CLI", "summary": "命令行复核 acquisition/export 完整性。"},
    {"id": "TG-M3-07", "module": "证据固定", "priority": "P0", "status": "done", "title": "TL 对象固定层", "summary": "每批次 raw/tl_objects.jsonl 保存 Telethon TL 对象重序列化载荷、TL layer、constructor、完整 SHA256，并进入 manifest；明确不等同于网络原始报文。"},

    # M4 view / search
    {"id": "TG-M4-01", "module": "展示与检索", "priority": "P1", "status": "done", "title": "Telegram 风格会话视图", "summary": "已有气泡、转发、引用补全、服务事件、互动、相册组及语音/视频/贴纸专用卡片。"},
    {"id": "TG-M4-02", "module": "展示与检索", "priority": "P0", "status": "done", "title": "按批次过滤并重算统计", "summary": "会话、消息、媒体、搜索按 acquisition 切片。"},
    {"id": "TG-M4-03", "module": "展示与检索", "priority": "P0", "status": "done", "title": "消息证据侧栏", "summary": "展示来源批次、完整媒体/TL载荷哈希、服务动作、转发/回复、互动、结构化元数据和导出入口。"},
    {"id": "TG-M4-04", "module": "展示与检索", "priority": "P1", "status": "planned", "title": "多条件高级搜索", "summary": "发送者、方向、时间、媒体、关键词、群/频道类型组合过滤。"},
    {"id": "TG-M4-05", "module": "展示与检索", "priority": "P1", "status": "done", "title": "更完整原版 TG 效果", "summary": "回复链、转发来源、服务消息、头像历史、相册组和语音/视频/贴纸卡片均已完成。"},
    {"id": "TG-M4-06", "module": "展示与检索", "priority": "P1", "status": "planned", "title": "消息级导出/摘录", "summary": "单条消息及上下文、媒体、哈希、来源打包。"},

    # M5 report
    {"id": "TG-M5-01", "module": "报告与移送", "priority": "P1", "status": "partial", "title": "人读 HTML/Markdown", "summary": "已有基础 view，需司法说明模板。"},
    {"id": "TG-M5-02", "module": "报告与移送", "priority": "P1", "status": "planned", "title": "取证说明书", "summary": "账号、来源、方法、过程、结果、限制。"},
    {"id": "TG-M5-03", "module": "报告与移送", "priority": "P1", "status": "planned", "title": "检查笔录/附件目录", "summary": "自动生成移送附件索引和 hash 表。"},
    {"id": "TG-M5-04", "module": "报告与移送", "priority": "P1", "status": "planned", "title": "可引用消息摘录包", "summary": "消息、上下文、媒体、哈希、来源可直接入报告。"},
]


def requirement_matrix() -> dict[str, Any]:
    by_status = Counter(r["status"] for r in TG_REQUIREMENTS)
    by_priority = Counter(r["priority"] for r in TG_REQUIREMENTS)
    by_module: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in TG_REQUIREMENTS:
        by_module[row["module"]].append(row)
    return {
        "schema_version": 1,
        "kind": "telegram_forensics_requirements",
        "total": len(TG_REQUIREMENTS),
        "summary": {
            "by_status": dict(sorted(by_status.items())),
            "by_priority": dict(sorted(by_priority.items())),
        },
        "modules": [{"name": name, "requirements": rows} for name, rows in by_module.items()],
        "requirements": TG_REQUIREMENTS,
    }
