# 晋江市虹启智信息咨询工作室
# 飞扬研发中心
# 负责人 吴赐虹
"""
通信协议定义模块。

控制端与被控端之间通过 HTTP + JSON 消息通信。
所有消息包含 type 字段标识消息类型，data 字段携带负载。
端到端使用配对码 + 会话令牌双重校验，禁止裸连。
"""

import json
import time
import uuid

# ===== 消息类型常量 =====
MSG_AUTH = "auth"                    # 控制端发送配对码请求授权
MSG_AUTH_RESULT = "auth_result"      # 被控端返回授权结果（含会话令牌）
MSG_EXECUTE = "execute"              # 控制端请求执行命令
MSG_EXEC_RESULT = "exec_result"      # 被控端返回执行结果
MSG_VERIFY = "verify"                # 控制端请求验证条件
MSG_VERIFY_RESULT = "verify_result"  # 被控端返回验证结果
MSG_ROLLBACK = "rollback"            # 控制端请求回滚
MSG_ROLLBACK_RESULT = "rollback_result"  # 被控端返回回滚结果
MSG_PING = "ping"                    # 心跳探测
MSG_PONG = "pong"                    # 心跳响应
MSG_ERROR = "error"                  # 错误消息
MSG_STATUS = "status"                # 查询被控端状态


def make_message(msg_type, data=None):
    """构造标准消息字典。"""
    return {
        "type": msg_type,
        "data": data or {},
        "timestamp": time.time(),
        "id": str(uuid.uuid4()),
    }


def serialize(msg):
    """将消息序列化为 JSON 字节串（UTF-8）。"""
    return json.dumps(msg, ensure_ascii=False).encode("utf-8")


def deserialize(raw_bytes):
    """将 JSON 字节串反序列化为消息字典。"""
    if isinstance(raw_bytes, str):
        return json.loads(raw_bytes)
    return json.loads(raw_bytes.decode("utf-8"))


def http_json_response(code=200, msg_type=MSG_ERROR, data=None):
    """构造 HTTP 响应体，返回 (状态码, JSON字节串)。"""
    body = serialize(make_message(msg_type, data))
    return code, body
