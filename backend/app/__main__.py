"""Start the backend:  python -m app   (or the `newsfeed` command after `pip install -e .`)

Set the login password:  python -m app set-password

Options:  --host 0.0.0.0  --port 8000  --reload (auto-restart on code changes, for development)
"""

import argparse
import sys

try:
    import uvicorn
except ModuleNotFoundError:
    sys.exit(
        f"The backend's dependencies aren't installed for this Python ({sys.executable}).\n"
        "Use the project's virtual environment instead:\n"
        "  run.bat   or   .\\run.ps1        (from the backend folder)\n"
        "  or:  .venv\\Scripts\\python -m app"
    )


def set_password() -> None:
    import getpass

    from app.auth import auth_file
    from app.auth import set_password as store

    print("Set the Newsfeed login password (stored hashed in the data folder).")
    while True:
        first = getpass.getpass("New password: ")
        if len(first) < 8:
            print("Use at least 8 characters.")
            continue
        if getpass.getpass("Repeat it: ") != first:
            print("They don't match; try again.")
            continue
        break
    store(first)
    print(f"Saved to {auth_file()}. Restart the server if it's running.")


def main() -> None:
    if len(sys.argv) > 1 and sys.argv[1] == "set-password":
        set_password()
        return
    parser = argparse.ArgumentParser(
        prog="newsfeed",
        description="Run the Newsfeed backend.  Other command:  set-password  (enable login).",
    )
    parser.add_argument("--host", default="127.0.0.1", help="interface to listen on (0.0.0.0 = all)")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--reload", action="store_true", help="restart automatically when code changes")
    args = parser.parse_args()
    uvicorn.run("app.main:app", host=args.host, port=args.port, reload=args.reload)


if __name__ == "__main__":
    main()
