# 晋江市虹启智信息咨询工作室
# 飞扬研发中心
# 负责人 吴赐虹
"""
会话管理模块。

管理配对码、会话令牌、会话状态。
配对码：一次性、有时效（默认 300 秒）、可撤销。
会话令牌：配对成功后颁发，后续请求需携带令牌。
"""

import time
import uuid
import threading


class PairingCode:
    """配对码：一次性、有时效。"""

    def __init__(self, ttl=300):
        self.code = uuid.uuid4().hex[:8].upper()
        self.created_at = time.time()
        self.ttl = ttl
        self.used = False
        self.revoked = False

    def is_valid(self):
        """检查配对码是否有效（未过期、未使用、未撤销）。"""
        if self.used or self.revoked:
            return False
        if time.time() - self.created_at > self.ttl:
            return False
        return True

    def consume(self):
        """消费配对码（一次性使用），成功返回 True。"""
        if not self.is_valid():
            return False
        self.used = True
        return True

    def revoke(self):
        """撤销配对码。"""
        self.revoked = True

    def remaining_seconds(self):
        """返回剩余有效秒数。"""
        remain = self.ttl - (time.time() - self.created_at)
        return max(0, int(remain))

    def __repr__(self):
        status = "有效" if self.is_valid() else "已失效"
        return f"PairingCode(code={self.code}, status={status}, ttl={self.remaining_seconds()}s)"


class Session:
    """远程会话。"""

    def __init__(self, pairing_code_str):
        self.session_id = str(uuid.uuid4())
        self.token = uuid.uuid4().hex
        self.pairing_code = pairing_code_str
        self.created_at = time.time()
        self.active = True
        self.operations = []

    def add_operation(self, op_desc):
        """记录会话操作。"""
        self.operations.append({
            "op": op_desc,
            "timestamp": time.time(),
        })

    def close(self):
        """关闭会话。"""
        self.active = False

    def __repr__(self):
        return f"Session(id={self.session_id[:8]}, active={self.active}, ops={len(self.operations)})"


class SessionManager:
    """会话管理器，管理所有配对码和会话。"""

    def __init__(self):
        self._pairing_codes = {}
        self._sessions = {}
        self._lock = threading.Lock()

    def create_pairing_code(self, ttl=300):
        """创建配对码，返回 PairingCode 对象。"""
        with self._lock:
            pc = PairingCode(ttl=ttl)
            self._pairing_codes[pc.code] = pc
            return pc

    def validate_pairing_code(self, code):
        """验证配对码是否有效（不消费）。"""
        with self._lock:
            pc = self._pairing_codes.get(code)
            if pc is None:
                return False
            return pc.is_valid()

    def create_session(self, code):
        """使用配对码创建会话（消费配对码），返回 Session 或 None。"""
        with self._lock:
            pc = self._pairing_codes.get(code)
            if pc is None or not pc.consume():
                return None
            session = Session(pc.code)
            self._sessions[session.token] = session
            return session

    def validate_token(self, token):
        """验证会话令牌，返回 Session 或 None。"""
        with self._lock:
            session = self._sessions.get(token)
            if session is None or not session.active:
                return None
            return session

    def close_session(self, token):
        """关闭会话。"""
        with self._lock:
            session = self._sessions.get(token)
            if session:
                session.close()

    def revoke_pairing_code(self, code):
        """撤销配对码。"""
        with self._lock:
            pc = self._pairing_codes.get(code)
            if pc:
                pc.revoke()

    def cleanup_expired(self):
        """清理过期配对码。"""
        with self._lock:
            expired = [
                code for code, pc in self._pairing_codes.items()
                if not pc.is_valid() and not pc.used
            ]
            for code in expired:
                del self._pairing_codes[code]
            return len(expired)

    def active_session_count(self):
        """返回活跃会话数。"""
        with self._lock:
            return sum(1 for s in self._sessions.values() if s.active)
