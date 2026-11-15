"""Move one account to a plan. Run it where the database is (DATA_DIR set the same as the server):

    python tools/set_plan.py someone@example.com max        (plans: free, basic, max)

Until charging starts everybody is on the default plan (DEFAULT_PLAN, free). This is how you give yourself, or a tester, Max.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def main(argv):
    from app import plans, users
    if len(argv) != 3:
        print("usage: python tools/set_plan.py email plan   (plans: " + ", ".join(plans.PLANS) + ")")
        return 2
    u = users.user_by_email(argv[1])
    if not u:
        print("no account with that email")
        return 1
    try:
        new = users.set_plan(u["id"], argv[2].strip().lower())
    except ValueError as e:
        print(str(e))
        return 1
    print(f"{new['email']}: {u['plan']} -> {new['plan']}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
