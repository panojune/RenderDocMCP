"""
RenderDoc Bridge Client
Communicates with the RenderDoc extension via file-based IPC.
"""

import json
import os
import tempfile
import time
import uuid
from typing import Any


# IPC directory (must match renderdoc_extension/socket_server.py)
IPC_DIR = os.path.join(tempfile.gettempdir(), "renderdoc_mcp")
REQUEST_FILE = os.path.join(IPC_DIR, "request.json")
RESPONSE_FILE = os.path.join(IPC_DIR, "response.json")
LOCK_FILE = os.path.join(IPC_DIR, "lock")


class RenderDocBridgeError(Exception):
    """Error communicating with RenderDoc bridge"""

    pass


class RenderDocBridge:
    """Client for communicating with RenderDoc extension via file-based IPC"""

    def __init__(self, host: str = "127.0.0.1", port: int = 19876):
        # host/port are kept for API compatibility but not used
        self.host = host
        self.port = port
        # Remote (on-device) replay can take minutes per request
        self.timeout = float(os.environ.get("RENDERDOC_MCP_TIMEOUT", "300"))

    def call(self, method: str, params: dict[str, Any] | None = None) -> Any:
        """Call a method on the RenderDoc extension"""
        # Check if IPC directory exists
        if not os.path.exists(IPC_DIR):
            raise RenderDocBridgeError(
                f"Cannot connect to RenderDoc MCP Bridge at {self.host}:{self.port}. "
                "Make sure RenderDoc is running with the MCP Bridge extension loaded."
            )

        request = {
            "id": str(uuid.uuid4()),
            "method": method,
            "params": params or {},
        }

        try:
            # Clean up any stale response file
            if os.path.exists(RESPONSE_FILE):
                os.remove(RESPONSE_FILE)

            # Create lock file to signal we're writing
            with open(LOCK_FILE, "w") as f:
                f.write("lock")

            # Write request
            with open(REQUEST_FILE, "w", encoding="utf-8") as f:
                json.dump(request, f)

            # Remove lock file to signal write complete
            os.remove(LOCK_FILE)

            # Wait for response
            start_time = time.time()
            while True:
                if os.path.exists(RESPONSE_FILE):
                    response = self._read_response()
                    if response is None:
                        # Still being written; keep polling
                        if time.time() - start_time > self.timeout:
                            raise RenderDocBridgeError("Request timed out")
                        continue

                    # Clean up response file
                    os.remove(RESPONSE_FILE)

                    # A response left over from an earlier, timed-out request: drop it
                    if response.get("id") != request["id"]:
                        continue

                    if "error" in response:
                        error = response["error"]
                        raise RenderDocBridgeError(f"[{error['code']}] {error['message']}")

                    return response.get("result")

                # Check timeout
                if time.time() - start_time > self.timeout:
                    raise RenderDocBridgeError("Request timed out")

                # Poll interval
                time.sleep(0.05)

        except RenderDocBridgeError:
            raise
        except Exception as e:
            raise RenderDocBridgeError(f"Communication error: {e}")

    @staticmethod
    def _read_response():
        """
        Read response.json once its size has stopped changing.

        Large responses (texture data, disassembly) take longer than a fixed short delay to
        be written; reading early gave "Expecting value" JSON errors.
        """
        last_size = -1
        for _ in range(600):
            time.sleep(0.05)
            try:
                size = os.path.getsize(RESPONSE_FILE)
            except OSError:
                return None
            if size > 0 and size == last_size:
                break
            last_size = size
        for _ in range(20):
            try:
                with open(RESPONSE_FILE, "r", encoding="utf-8") as f:
                    return json.load(f)
            except (ValueError, OSError):
                time.sleep(0.1)
        return None
