"""Simulated network receipt printer (CSC411 Unit 3 - socket programming).

Post-office receipt printers usually listen on raw TCP port 9100. This script
is a small multi-client TCP server that "prints" whatever the EPTC system
sends. Start it, then run the API with RECEIPT_PRINTER=127.0.0.1:9100 and
every counter payment will appear here.

    python scripts/receipt_printer.py            # server on 0.0.0.0:9100
    python scripts/receipt_printer.py --test     # client: send a test page
"""
import socket
import sys
import threading

HOST, PORT = "0.0.0.0", 9100
CUT = b"\x1dV\x00"  # ESC/POS paper cut command marks the end of a receipt


def handle(conn: socket.socket, addr) -> None:
    buf = b""
    with conn:
        while chunk := conn.recv(4096):
            buf += chunk
            while CUT in buf:
                page, buf = buf.split(CUT, 1)
                print(f"\n===== receipt from {addr[0]}:{addr[1]} =====\n{page.decode(errors='replace')}\n===== [cut] =====", flush=True)


def serve() -> None:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as srv:
        srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        srv.bind((HOST, PORT))
        srv.listen()
        print(f"Receipt printer listening on {HOST}:{PORT}", flush=True)
        while True:
            conn, addr = srv.accept()
            threading.Thread(target=handle, args=(conn, addr), daemon=True).start()  # one thread per client


def test_page() -> None:
    with socket.create_connection(("127.0.0.1", PORT), timeout=3) as s:
        s.sendall(b"EPTC TEST PAGE\nPrinter OK\n" + CUT)
    print("test page sent")


if __name__ == "__main__":
    test_page() if "--test" in sys.argv else serve()
