"""Read what paid people sent through the Request button. Run it where the database is (DATA_DIR set like the server):

    python tools/requests_tool.py list [new|done]       one line each (LINK = the text has a web address: be careful)
    python tools/requests_tool.py show 12               the full request
    python tools/requests_tool.py export 12 some_folder  writes request_12.txt and request_12.png there
    python tools/requests_tool.py done 12               marks it done

Pictures were re-drawn as fresh PNG files when they arrived, but still open them on a computer you trust, and do not click
links inside a request. Whether a request is a scam is for a person to judge.
"""
import os
import shutil
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def when(ts):
    return time.strftime("%Y-%m-%d %H:%M SGT", time.gmtime(ts + 8 * 3600))


def main(argv, out=print):
    from app import feedback
    if len(argv) < 2 or argv[1] not in ("list", "show", "export", "done"):
        out(__doc__)
        return 2
    cmd = argv[1]
    if cmd == "list":
        status = argv[2] if len(argv) > 2 else None
        if status not in (None, "new", "done"):
            out("status must be new or done")
            return 2
        for r in feedback.rows(status):
            first = r["text"].replace("\n", " ")[:70]
            out(f"#{r['id']} {when(r['created'])} {r['email']} [{r['status']}]{' PIC' if r['image'] else ''}{' LINK' if r['link'] else ''}  {first}")
        return 0
    try:
        rid = int(argv[2])
    except (IndexError, ValueError):
        out("give the request number")
        return 2
    r = feedback.get(rid)
    if not r:
        out("no such request")
        return 1
    if cmd == "done":
        feedback.mark(rid, "done")
        out(f"#{rid} marked done")
        return 0
    head = f"#{r['id']}  {when(r['created'])}  {r['email']}  [{r['status']}]  terms v{r['terms_version']}" + ("  LINK in text" if r["link"] else "")
    if cmd == "show":
        out(head + "\n\n" + r["text"] + ("\n\n(has a picture: use export)" if r["image"] else ""))
        return 0
    if len(argv) < 4:
        out("give a folder")
        return 2
    os.makedirs(argv[3], exist_ok=True)
    with open(os.path.join(argv[3], f"request_{rid}.txt"), "w", encoding="utf-8") as f:
        f.write(head + "\n\n" + r["text"] + "\n")
    p = feedback.image_path(r["image"]) if r["image"] else None
    if p:
        shutil.copyfile(p, os.path.join(argv[3], f"request_{rid}.png"))
    out(f"written to {argv[3]}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
