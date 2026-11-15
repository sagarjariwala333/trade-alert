"""Give someone a new password (they forgot theirs). Run it where the database is (DATA_DIR set the same as the server):

    python tools/reset_password.py someone@example.com

It asks you to type the new password (nothing is shown on screen), sets it, and logs that person out on every device.
First make sure the person really is the owner of that email address. Send them the new password by a private way and tell
them to change it in Settings.
"""
import getpass
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def main(argv, ask=getpass.getpass):
    from app import users
    if len(argv) != 2:
        print("usage: python tools/reset_password.py email")
        return 2
    u = users.user_by_email(argv[1])
    if not u:
        print("no account with that email")
        return 1
    new = ask("New password (at least 8 characters): ")
    if new != ask("Type it again: "):
        print("the two did not match, nothing changed")
        return 1
    try:
        users.set_password(u["id"], new)
    except ValueError as e:
        print(str(e))
        return 1
    print(f"{u['email']}: new password set, logged out everywhere")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
