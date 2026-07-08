def with_environment_hint(detail, warnings):
    detail = str(detail or "").strip()
    warnings = list(warnings or [])
    if not warnings:
        return detail
    hint = "；".join(warnings[:3])
    if not hint:
        return detail
    if hint in detail:
        return detail
    return f"{detail}；环境提示：{hint}" if detail else f"环境提示：{hint}"


def classify_pack_result_message(status, reason_text=""):
    if status == "success":
        return "伪装完成：已生成输出"
    if status == "partial":
        return "部分完成：请查看日志"
    text = str(reason_text or "")
    if "素材池" in text:
        return "伪装失败：素材池异常"
    if "文件夹不存在" in text:
        return "伪装失败：文件夹不存在"
    if "核心压缩" in text or "压缩包生成" in text:
        return "伪装失败：压缩失败"
    if "ZIP" in text:
        return "伪装失败：ZIP包装失败"
    if "Onion" in text or "cryptography" in text:
        return "伪装失败：Onion封装失败"
    if "媒体注入" in text or "体积校验" in text:
        return "伪装失败：媒体注入失败"
    if "超时" in text:
        return "伪装失败：命令超时"
    if "异常" in text:
        return "伪装失败：任务异常"
    if "输出" in text or "新增" in text:
        return "伪装失败：无有效输出"
    return "伪装失败：请查看日志"


def classify_unpack_result_message(status, reason_text=""):
    if status == "success":
        return "解包完成：已检测到输出"
    if status == "partial":
        return "部分完成：请查看日志"

    text = str(reason_text or "")
    password_error_keywords = (
        "密码错误",
        "密码不正确",
        "不正确",
        "解密失败",
        "未完成解密",
        "CRC",
        "校验失败",
        "返回码 3",
        "返回码3",
        "Wrong password",
        "Data Error",
    )
    if any(keyword in text for keyword in password_error_keywords):
        return "解包失败：密码错误"
    if "取消" in text or "未完成" in text or "交互式" in text:
        return "解包未完成：密码输入取消"
    if "密码" in text:
        return "解包失败：密码错误"
    if "Onion" in text:
        return "解包失败：Onion 包无法解封"
    if "分卷" in text or "首卷" in text or "不连续" in text:
        return "解包失败：分卷不完整"
    if "源文件不存在" in text:
        return "解包失败：源文件不存在"
    if "超时" in text:
        return "解包失败：命令超时"
    if "异常" in text:
        return "解包失败：任务异常"
    if "输出" in text or "新增" in text:
        return "解包失败：无有效输出"
    return "解包失败：请查看日志"
