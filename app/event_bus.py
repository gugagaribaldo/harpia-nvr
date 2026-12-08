"""In-process publish/subscribe for Server-Sent Events.

Producers (recorder events, camera and user changes, audit entries) publish
small messages; each /api/stream connection waits on the bus and forwards
the messages its user is allowed to see.
"""

import threading
import time
from collections import deque


class EventBus:
    def __init__(self, history=1000):
        self.condition = threading.Condition()
        self.history = deque(maxlen=history)
        self.sequence = 0

    def publish(self, kind, data=None, *, camera_id=None, audience="all"):
        """audience: 'all' signed-in users, or 'admin' only."""
        with self.condition:
            self.sequence += 1
            self.history.append(
                {
                    "id": self.sequence,
                    "kind": kind,
                    "data": data or {},
                    "camera_id": camera_id,
                    "audience": audience,
                    "at": time.time(),
                }
            )
            self.condition.notify_all()
            return self.sequence

    def latest(self):
        with self.condition:
            return self.sequence

    def wait(self, after, timeout):
        """Return messages newer than `after`, waiting up to timeout seconds."""
        deadline = time.monotonic() + timeout
        with self.condition:
            while self.sequence <= after:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return []
                self.condition.wait(remaining)
            return [message for message in self.history if message["id"] > after]


def visible_to(message, *, role, camera_ids):
    """Whether a message may be sent to a user with this role and scope."""
    if message["audience"] == "admin" and role != "admin":
        return False
    camera_id = message.get("camera_id")
    if camera_id and camera_ids is not None and camera_id not in camera_ids:
        return False
    return True
