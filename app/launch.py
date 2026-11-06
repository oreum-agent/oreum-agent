"""start.bat이 부르는 실행기: 비어 있는 포트를 골라 오름(Streamlit)을 띄웁니다.

예전엔 8501 포트를 고정으로 써서, 다른 프로그램(또는 이미 켜 둔 오름)이 그 포트를 쓰면 오름이 뜨지 않았습니다.
8501부터 8510까지 차례로 보고 처음 비어 있는 포트를 씁니다. 불러오는 중 화면(loading.html)도 같은 범위를
차례로 보며 오름만 가진 그림(app/static/oreum-ping.png)이 받아지는 포트로 넘어갑니다.
"""

from __future__ import annotations

import socket
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PORTS = range(8501, 8511)  # loading.html의 PORTS와 같아야 함


def free_port(ports=PORTS, host: str = "127.0.0.1") -> int | None:
    """처음 비어 있는 포트. 모두 쓰이고 있으면 None."""
    for port in ports:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind((host, port))
            except OSError:
                continue
            return port
    return None


def main() -> int:
    port = free_port()
    if port is None:
        print(f"[오름] {PORTS.start}~{PORTS.stop - 1}번 포트를 모두 다른 프로그램이 쓰고 있습니다.")
        print("[오름] 켜 둔 오름 창이나 다른 프로그램을 닫고 start.bat을 다시 실행해 주세요.")
        return 1
    if port != PORTS.start:
        print(f"[오름] {PORTS.start}번 포트를 다른 프로그램이 쓰고 있어 {port}번 포트로 엽니다.")
    print(f"[오름] 주소: http://127.0.0.1:{port}")
    from streamlit.web import cli

    sys.argv = ["streamlit", "run", str(ROOT / "app" / "main.py"), "--server.port", str(port)]
    return cli.main()


if __name__ == "__main__":
    sys.exit(main())
