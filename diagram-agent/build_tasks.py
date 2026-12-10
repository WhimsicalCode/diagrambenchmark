"""Build the fixed tasks of the Diagram Agent benchmark from their public sources.

Every task is built from a real public document, pinned to a commit or a dated
version, so anyone can rebuild the task files and check them against the sources:

    uv run diagram-agent/build_tasks.py          # writes diagram-agent/tasks/<id>.json

Checklists come from the sources themselves (PEP 1's status diagram, the SQL's foreign
keys, the compose file's dependencies, the RFCs' steps, the GDPR's structure,
webmachine's decision flow), never from a model's answer.
"""

import json
import re
import urllib.request
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent
CACHE = Path("~/.cache/thediagrambenchmark/sources").expanduser()


def fetch(url):
    """A source document, cached by URL (sources are pinned, so they never change)."""
    path = CACHE / re.sub(r"[^A-Za-z0-9._-]+", "_", url)[-180:]
    if not path.exists():
        CACHE.mkdir(parents=True, exist_ok=True)
        request = urllib.request.Request(url, headers={"User-Agent": "TheDiagramBenchmark-harness/0.1"})
        with urllib.request.urlopen(request, timeout=60) as response:
            path.write_bytes(response.read())
    return path.read_text(encoding="utf-8-sig")


def gh(repo, commit, path):
    return f"https://raw.githubusercontent.com/{repo}/{commit}/{path}"


def word(pattern):
    return rf"(?<![a-z0-9]){pattern}(?![a-z0-9])"


# ---------------------------------------------------------------- F1: PEP lifecycle

PEP_REPO, PEP_COMMIT = "python/peps", "dfc3d959d05476349091722f92bcff9dc0d50528"


def clean_rst(text):
    text = re.sub(r"^\.\. _[^:]+:.*$", "", text, flags=re.M)                # link targets
    text = re.sub(r"^\.\. image::.*(\n   .*)*", "", text, flags=re.M)         # images
    text = re.sub(r":pep:`(\d+)`", r"PEP \1", text)
    text = re.sub(r"`([^`<]+?)\s*<[^>]+>`_+", r"\1", text)                   # `text <url>`_
    text = re.sub(r"`([^`]+)`_+", r"\1", text)                               # `name`_
    text = re.sub(r"``([^`]+)``", r"\1", text)
    text = re.sub(r"^[-=~^]{3,}$", "", text, flags=re.M)                     # title underlines
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def pep_lifecycle():
    source = fetch(gh(PEP_REPO, PEP_COMMIT, "peps/pep-0001.rst"))
    section = source[source.index("\nPEP Workflow\n"):source.index("\nPEP Maintenance\n")]
    # The text points at PEP 1's status diagram, which the agent can't see.
    section = section.replace("The possible paths of the status of PEPs are as follows:", "")
    section = section.replace('While not shown in the diagram, "Accepted"', '"Accepted"')
    text = clean_rst(section)
    status = {
        "draft": {"all": [word("draft")]},
        "accepted": {"all": [word("accept(ed|ance)?")], "none": ["provision"]},
        "provisional": {"all": ["provision"]},
        "final": {"all": [word("final")]},
        "rejected": {"all": ["reject"]},
        "withdrawn": {"all": ["withdr"]},
        "deferred": {"all": ["defer"]},
        "superseded": {"all": ["supersed"]},
        "active": {"all": [word("active")]},
    }
    transitions = [
        ["accepted", "final"], ["provisional", "final"], ["provisional", "rejected"],
        ["provisional", "withdrawn"], ["draft", "withdrawn"], ["draft", "deferred"], ["deferred", "draft"],
        {"any": [["draft", "provisional"], ["accepted", "provisional"]]},
        {"any": [["final", "superseded"], ["active", "superseded"], ["accepted", "superseded"]]},
    ]
    turn1 = {"nodes": status, "edges": transitions + [["draft", "accepted"], ["draft", "rejected"]]}
    decision = {"all": ["council|delegate|decid|decision|review|pronounce|resolution"],
                # "Final" the status, not "Final review & decision"
                "none": ["defer", "withdr", "supersed", word("final") + r"(?!\s*(review|decision))"]}
    # the new decision step may also lead to Provisional, a decision outcome too
    turn2_transitions = [t for t in transitions if not (isinstance(t, dict) and ["draft", "provisional"] in t["any"])]
    turn2_transitions.append({"any": [["draft", "provisional"], ["accepted", "provisional"], ["decision", "provisional"]]})
    turn2 = {"nodes": {**status, "decision": decision},
             "edges": turn2_transitions + [["draft", "decision"], ["decision", "accepted"], ["decision", "rejected"]]}
    return {
        "id": "pep-lifecycle", "status": "fixed", "kind": "flowchart", "size": "medium",
        "source": {"title": "PEP 1, PEP Purpose and Guidelines: sections PEP Workflow to PEP Review & Resolution",
                   "url": f"https://github.com/{PEP_REPO}/blob/{PEP_COMMIT}/peps/pep-0001.rst",
                   "licence": "public domain or CC0-1.0",
                   "edits": "reStructuredText markup removed; the image of PEP 1's status diagram and the two "
                            "sentences pointing at it removed (the diagram is the checklist)"},
        "turns": [
            {"prompt": "Here's how Python's PEP process works. Draw a flowchart of the statuses a PEP can go "
                       "through and what moves it from one status to the next.\n\n" + text,
             "checklist": turn1},
            {"prompt": "Show where the Steering Council or the PEP-Delegate makes the decision: add that step "
                       "between Draft and the accepted and rejected outcomes.",
             "checklist": turn2},
        ],
    }


# ---------------------------------------------------------------- F2: Chinook ER diagram

CHINOOK_REPO, CHINOOK_COMMIT = "lerocha/chinook-database", "c14389e4466cb2dac9fe97782b8dfc6113ed3ae2"


def chinook_er():
    sql = fetch(gh(CHINOOK_REPO, CHINOOK_COMMIT, "ChinookDatabase/DataSources/Chinook_Sqlite.sql"))
    creates = re.findall(r"CREATE TABLE \[\w+\]\s*\(.*?\);", sql, re.S)
    tables, relations = {}, []
    for create in creates:
        name = re.match(r"CREATE TABLE \[(\w+)\]", create).group(1)
        columns = re.findall(r"^\s*\[(\w+)\]\s+[A-Z]", create, re.M)
        keys = re.findall(r"PRIMARY KEY\s*\(([^)]*)\)", create) + re.findall(r"FOREIGN KEY \(\[(\w+)\]\)", create)
        keys = [k for group in keys for k in re.findall(r"\w+", group)]
        tables[name.lower()] = {"name": name, "key_columns": list(dict.fromkeys(keys)),
                                "columns": [c for c in columns if c not in keys]}
        for target in re.findall(r"REFERENCES \[(\w+)\]", create):
            relations.append([name.lower(), target.lower()])
    review = {"name": "Review", "name_pattern": "review", "key_columns": [],
              "key_patterns": ["rating|score|stars", "comment|text|body|content", "date|_at|time|created|posted"]}
    return {
        "id": "chinook-er", "status": "fixed", "kind": "er", "size": "medium",
        "source": {"title": "Chinook sample database, SQLite schema (the CREATE TABLE statements)",
                   "url": f"https://github.com/{CHINOOK_REPO}/blob/{CHINOOK_COMMIT}/ChinookDatabase/DataSources/Chinook_Sqlite.sql",
                   "licence": "MIT", "edits": "only the CREATE TABLE statements, verbatim"},
        "turns": [
            {"prompt": "Make an ER diagram of this database.\n\n" + "\n\n".join(creates),
             "checklist": {"tables": tables, "relations": relations}},
            {"prompt": "Add a Review table: a customer reviews a track, with a rating from 1 to 5, a comment and a date.",
             "checklist": {"tables": {**tables, "review": review},
                           "relations": relations + [["review", "customer"], ["review", "track"]]}},
        ],
    }


# ---------------------------------------------------------------- F3: Supabase architecture

SUPA_REPO = "supabase/supabase"
SUPA_COMPOSE = "d65dacdb74d173f73839c98c09d74ddcc88a6502"
SUPA_ROUTES = "33347098405681d37f9de86db50cc3bd012a1db2"
SUPA_ENV = "5be1d76ba765fe19cfcdb103e9ea64eba83ed8ae"


def supabase_architecture():
    compose = yaml.safe_load(fetch(gh(SUPA_REPO, SUPA_COMPOSE, "docker/docker-compose.yml")))
    routes = fetch(gh(SUPA_REPO, SUPA_ROUTES, "docker/volumes/api/envoy/lds.template.yaml"))
    env = fetch(gh(SUPA_REPO, SUPA_ENV, "docker/.env.example"))
    trimmed = {}
    for name, svc in compose["services"].items():
        keep = {"image": svc.get("image")}
        if svc.get("depends_on"):
            keep["depends_on"] = sorted(svc["depends_on"])
        variables = svc.get("environment") or {}
        variables = {k: v for k, v in variables.items()
                     if re.search(r"(URL|URI|HOST)$", k) and k not in ("SUPABASE_PUBLIC_URL", "API_EXTERNAL_URL",
                                                                        "GOTRUE_SITE_URL", "HOSTNAME")
                     and not re.search(r"SMTP|API_HOST|ADMIN_SERVER", k)}
        if variables:
            keep["environment"] = variables
        trimmed[name] = keep
    by_cluster = {}
    for prefix, cluster in re.findall(r"(?:prefix|path): (/[^\s]*)[\s\S]*?cluster: ([a-z]+)", routes):
        by_cluster.setdefault(cluster, set()).add(prefix)
    route_lines = "\n".join(f"  {c}: {', '.join(sorted(p)[:3])}" for c, p in sorted(by_cluster.items()))
    host = re.search(r"^POSTGRES_HOST=(\S+)", env, re.M).group(1)
    text = (yaml.safe_dump({"services": trimmed}, sort_keys=False, width=200).strip()
            + f"\n\n# .env\nPOSTGRES_HOST={host}\n\n# API gateway (api-gw) routes, by path prefix\n" + route_lines)
    services = {
        "studio": {"all": ["studio"]},
        "gateway": {"all": ["gateway|api.?gw|envoy|kong"]},
        "auth": {"all": [word("auth") + "|gotrue"], "none": ["storage", "studio"]},
        "rest": {"all": ["postgrest|" + word("rest") + "|graphql"], "none": ["realtime"]},
        "realtime": {"all": ["realtime"]},
        "storage": {"all": ["storage"]},
        "imgproxy": {"all": ["imgproxy|image proxy"]},
        "meta": {"all": [word("meta") + "|pg.?meta|postgres.?meta"], "none": ["studio"]},
        "functions": {"all": ["function|edge"]},
        "db": {"all": [word("db") + "|database|" + word("postgres") + "|postgresql"],
               "none": ["postgrest", "meta", "supavisor", "pool"]},
        "supavisor": {"all": ["supavisor|pooler"]},
    }
    gateway_services = ["auth", "rest", "realtime", "storage", "functions", "meta"]
    edges = ([["gateway", s] for s in gateway_services + ["studio"]]
             # not studio -> db: Studio holds the database's address but queries it through
             # postgres-meta, sending meta the connection string (apps/studio/lib/api/self-hosted/
             # query.ts, checked 2026-12-10): drawing it isn't wrong, leaving it out isn't either
             + [[s, "db"] for s in ["auth", "rest", "realtime", "storage", "meta", "supavisor", "functions"]]
             + [["storage", "imgproxy"], ["studio", "meta"]])
    turn1 = {"nodes": services, "edges": edges, "undirected": True}
    turn2 = {**turn1, "groups": [{"members": gateway_services, "excluding": ["db"]}], "below": [["db", "all"]]}
    return {
        "id": "supabase-architecture", "status": "fixed", "kind": "architecture", "size": "medium",
        "source": {"title": "Supabase self-hosting: docker-compose.yml, the API gateway's routes and .env.example",
                   "url": f"https://github.com/{SUPA_REPO}/tree/{SUPA_COMPOSE}/docker",
                   "licence": "Apache-2.0",
                   "edits": "the compose file trimmed to images, depends_on and the URL and host variables; the "
                            "gateway's routes summarized as prefixes per service; POSTGRES_HOST from .env.example"},
        "turns": [
            {"prompt": "Draw the architecture of this stack: the services and what talks to what.\n\n" + text,
             "checklist": turn1},
            {"prompt": "Group the services behind the API gateway, and put the database at the bottom.",
             "checklist": turn2},
        ],
    }


# ---------------------------------------------------------------- F4: OAuth with PKCE

def rfc_section(text, start, end):
    section = text[text.index(start):text.index(end, text.index(start))]
    section = re.sub(r"\n[^\n]*\[Page \d+\]\n\f?\nRFC [^\n]*\n", "\n", section)   # page breaks
    lines = section.splitlines()
    out, in_figure = [], False
    for line in lines:  # leave the ASCII figures out: the task is reading the spec
        if re.match(r"\s*\+-{3,}", line) or re.search(r"Figure \d+:", line):
            in_figure = not re.search(r"Figure \d+:", line) or False
            continue
        if in_figure or re.match(r"\s*[|^v(+'<>-]", line) and "|" in line:
            continue
        out.append(line)
    return re.sub(r"\n{3,}", "\n\n", "\n".join(out)).strip()


def oauth_sequence():
    rfc6749 = fetch("https://www.rfc-editor.org/rfc/rfc6749.txt")
    rfc7636 = fetch("https://www.rfc-editor.org/rfc/rfc7636.txt")
    code_flow = rfc6749[rfc6749.index("4.1.  Authorization Code Grant\n"):]
    intro = code_flow[:code_flow.index("     +----------+")].strip()
    steps = code_flow[code_flow.index("   The flow illustrated in Figure 3"):code_flow.index("4.1.1.  Authorization Request")]
    pkce = rfc7636[rfc7636.index("   This specification adds additional parameters"):rfc7636.index("2.  Notational Conventions")]
    unpage = lambda s: re.sub(r"\n+[^\n]*\[Page \d+\]\n\f?\n?RFC [^\n]*\n+", "\n\n", s).strip()
    denied = rfc6749[rfc6749.index("4.1.2.1.  Error Response"):rfc6749.index("4.1.3.  Access Token Request")]
    start = rfc7636.index("4.6.  Server Verifies code_verifier")
    mismatch = rfc7636[start:rfc7636.index("\n5.  ", start)]
    refreshing = rfc6749[rfc6749.index("\n6.  Refreshing an Access Token"):rfc6749.index("\n7.  Accessing Protected Resources")]
    text = (intro + "\n\n" + unpage(steps).replace("The flow illustrated in Figure 3 includes", "The flow includes")
            + "\n\n" + unpage(denied)
            + "\n\nRFC 7636 (PKCE):\n\n" + unpage(pkce).replace(", shown in abstract form in\n   Figure 2", "")
            + "\n\n" + unpage(mismatch))
    participants = {
        # "User-Agent" is the browser, but "Resource Owner (User-Agent)", user and browser on one
        # lifeline (they may merge), is the user too
        "user": {"all": [r"resource owner|(?<![a-z0-9])user(?![a-z0-9-])(?!\s*agent)|end.?user|person|customer"]},
        "browser": {"all": ["user.?agent|browser"]},
        "client": {"all": [word("client") + "|" + word("app") + "|application"], "none": ["server"]},
        "server": {"all": ["authori[sz]ation|auth server|authz|token endpoint|identity provider|" + word("idp")]},
    }
    messages = [
        # before the code comes back, in either order: the challenge reaches the server (on
        # the request, or recorded at the server), and the user authenticates
        {"together": [
            # sent on the redirect through the browser (RFC 6749 step A), or straight to the server
            {"from": ["client", "browser", "server"], "to": ["server", "browser"], "label": "challenge|t\\(code|transform"},
            {"from": ["server", "browser", "user"], "to": ["server", "browser", "user"],
             "label": "authenticat|log.?in|sign.?in|consent|grant|approve|credential"}]},
        # error paths ("branch"): after the step that leads to them, anywhere after that, each
        # on its own arrow. If the user denies access, an error instead of the code (RFC 6749
        # 4.1.2.1)
        {"from": ["server", "browser"], "to": ["browser", "client"], "label": "denied|error", "branch": True},
        {"from": ["server", "browser"], "to": ["browser", "client"], "label": "code"},
        {"from": ["client"], "to": ["server"], "label": "verifier"},
        # if the verifier doesn't match the challenge, invalid_grant instead of tokens (RFC 7636 4.6)
        {"from": ["server"], "to": ["client"], "label": "invalid.?grant|error|mismatch|reject", "branch": True},
        {"from": ["server"], "to": ["client"], "label": "token"},
    ]
    # the refresh request, then an error if the refresh fails, or a new access token (RFC 6749 6):
    # a scenario of its own, in its own order, wherever it's drawn ("anywhere": it needn't come
    # after the login flow, e.g. a second diagram above the first)
    refresh = [{"from": ["client"], "to": ["server"], "label": "refresh", "anywhere": True},
               {"from": ["server"], "to": ["client"], "label": "invalid|error|expired|revoked|reject", "branch": True},
               {"from": ["server"], "to": ["client"], "label": "token"}]
    # a native sequence-diagram object, not shapes drawn to look like one (decided 2026-12-03:
    # it keeps lifelines and messages in order as you change it)
    turn1 = {"participants": participants, "may_merge": [["user", "browser"]], "messages": messages,
             "requires_object": "sequence"}
    return {
        "id": "oauth-pkce-sequence", "status": "fixed", "kind": "sequence", "size": "medium",
        "source": {"title": "RFC 6749 sections 4.1 (authorization code grant, with 4.1.2.1 error response) and 6 "
                            "(refreshing an access token), RFC 7636 sections 1.1 (PKCE) and 4.6 (verification)",
                   "url": "https://www.rfc-editor.org/rfc/rfc6749#section-4.1, https://www.rfc-editor.org/rfc/rfc6749#section-6, "
                          "https://www.rfc-editor.org/rfc/rfc7636#section-1.1, https://www.rfc-editor.org/rfc/rfc7636#section-4.6",
                   "licence": "IETF Trust Legal Provisions (excerpts with attribution)",
                   "edits": "the ASCII figures and page breaks removed; the steps' text verbatim"},
        "turns": [
            {"prompt": "Draw a sequence diagram of this login flow, including what happens when it fails.\n\n"
                       + text, "checklist": turn1},
            {"prompt": "Add what happens when the access token expires: the client uses the refresh token to get a "
                       "new one, as this section of the same RFC describes.\n\n" + unpage(refreshing),
             "checklist": {**turn1, "messages": messages + refresh}},
        ],
    }


# ---------------------------------------------------------------- F5: GDPR mind map

GDPR = [
    ("Section 1", "Transparency and modalities", [
        ("12", "Transparent information, communication and modalities for the exercise of the rights of the data subject")]),
    ("Section 2", "Information and access to personal data", [
        ("13", "Information to be provided where personal data are collected from the data subject"),
        ("14", "Information to be provided where personal data have not been obtained from the data subject"),
        ("15", "Right of access by the data subject")]),
    ("Section 3", "Rectification and erasure", [
        ("16", "Right to rectification"),
        ("17", "Right to erasure (‘right to be forgotten’)"),
        ("18", "Right to restriction of processing"),
        ("19", "Notification obligation regarding rectification or erasure of personal data or restriction of processing"),
        ("20", "Right to data portability")]),
    ("Section 4", "Right to object and automated individual decision-making", [
        ("21", "Right to object"),
        ("22", "Automated individual decision-making, including profiling")]),
    ("Section 5", "Restrictions", [("23", "Restrictions")]),
]
ERASURE_EXCEPTIONS = [
    ("freedom of expression and information", "expression"),
    ("compliance with a legal obligation, or a task carried out in the public interest or in the exercise of "
     "official authority", "legal obligation|official authority|public interest task|task carried out"),
    ("reasons of public interest in the area of public health", "health"),
    ("archiving purposes in the public interest, scientific or historical research purposes or statistical purposes",
     "archiv|research|statistic"),
    ("the establishment, exercise or defence of legal claims", "legal claim|claims"),
]


def gdpr_mindmap():
    art = lambda n: rf"art(icle)?\.?\s*{n}(?![0-9])"
    section = lambda n: rf"section {n}(?![0-9])|(?<![a-z0-9])s{n}(?![0-9])"
    rules = {
        "root": {"all": ["gdpr|data subject|your data|rights|personal data"],
                 "none": ["section", "article|art\\.", "access|rectif|erasure|portab|object|automat|restrict|transparen"]},
        "s1": {"all": ["transparen|modalit|" + section(1)], "none": [section("[2-5]")]},
        "s2": {"all": ["information (and|&) access|access to personal data|" + section(2)], "none": [section("[13-5]")]},
        "s3": {"all": ["rectification (and|&) erasure|" + section(3)], "none": [section("[124-5]"), "notif"]},
        "s4": {"all": ["object|automated|" + section(4)], "none": [section("[1-35]"), "art(icle)?\\.?\\s*2[12]"]},
        "s5": {"all": ["restrictions|" + section(5)], "none": ["processing", section("[1-4]")]},
        "a12": {"all": [art(12) + "|transparent information"]},
        "a13": {"all": [art(13) + "|collected from|(obtained|collected) directly|from the data subject"],
                "none": ["not (been )?(obtained|collected)|indirect"]},
        "a14": {"all": [art(14) + "|not (been )?(obtained|collected)|indirect"]},
        "a15": {"all": [art(15) + "|right of access|access by"]},
        "a16": {"all": [art(16) + "|rectification"], "none": ["erasure|notif|section"]},
        "a17": {"all": [art(17) + "|erasure|forgotten"], "none": ["rectification|notif|section"]},
        "a18": {"all": [art(18) + "|restriction of processing"], "none": ["notif"]},
        "a19": {"all": [art(19) + "|notification|notify"]},
        "a20": {"all": [art(20) + "|portab"]},
        "a21": {"all": [art(21) + "|right to object"], "none": ["automat"]},
        "a22": {"all": [art(22) + "|automated|profiling"], "none": ["right to object and"]},
        "a23": {"all": [art(23) + "|restrictions"], "none": ["processing"]},
    }
    edges = []
    for i, (_, _, articles) in enumerate(GDPR, start=1):
        edges.append(["root", f"s{i}"])
        edges += [[f"s{i}", f"a{n}"] for n, _ in articles]
    # a native mind-map object, not shapes drawn to look like one (decided 2026-12-03: its
    # layout follows its branches as you add to it)
    turn1 = {"nodes": rules, "edges": edges, "undirected": True,
             "may_merge": [["s1", "a12"], ["s5", "a23"]], "requires_object": "mindmap"}
    exceptions = {f"x{i}": {"all": [pattern]} for i, (_, pattern) in enumerate(ERASURE_EXCEPTIONS, start=1)}
    turn2 = {**turn1, "nodes": {**rules, **exceptions},
             "edges": edges + [["a17", f"x{i}"] for i in range(1, 6)]}
    outline = "Chapter III, Rights of the data subject\n" + "\n".join(
        f"{section}: {title}\n" + "\n".join(f"  Article {n}: {t}" for n, t in articles)
        for section, title, articles in GDPR)
    return {
        "id": "gdpr-rights-mindmap", "status": "fixed", "kind": "mindmap", "size": "small",
        "source": {"title": "Regulation (EU) 2016/679 (GDPR), Chapter III: section and article titles; "
                            "Article 17(3)",
                   "url": "https://eur-lex.europa.eu/legal-content/EN/TXT/HTML/?uri=CELEX:32016R0679",
                   "licence": "EU legal texts, reuse authorised (Commission Decision 2011/833/EU)",
                   "edits": "titles verbatim; Article 17(3)'s five points shortened to their subject"},
        "turns": [
            {"prompt": "Make a mind map of the rights people have over their data under the GDPR.\n\n" + outline,
             "checklist": turn1},
            {"prompt": "Under the right to erasure, add the exceptions, when erasure doesn't apply because "
                       "processing is necessary:\n" + "\n".join(f"- for {e}" for e, _ in ERASURE_EXCEPTIONS),
             "checklist": turn2},
        ],
    }


# ---------------------------------------------------------------- F6: HTTP decision flow

WM_REPO, WM_COMMIT = "webmachine/webmachine-ruby", "083e7575d998c544a04ea063f535c2551d8a58d7"
# From lib/webmachine/decision/flow.rb at WM_COMMIT: each decision, read by hand for which
# branch is yes and which is no (the code doesn't always list yes first).
DECISIONS = [
    ("B13", "Service available?", "B12", "503"), ("B12", "Known method?", "B11", "501"),
    ("B11", "URI too long?", "414", "B10"), ("B10", "Method allowed?", "B9", "405"),
    ("B9", "Content-MD5 present?", "B9a", "B9b"), ("B9a", "Content-MD5 valid?", "B9b", "400"),
    ("B9b", "Malformed?", "400", "B8"), ("B8", "Authorized?", "B7", "401"),
    ("B7", "Forbidden?", "403", "B6"), ("B6", "Okay Content-* headers?", "B5", "501"),
    ("B5", "Known Content-Type?", "B4", "415"), ("B4", "Request entity too large?", "413", "B3"),
    ("B3", "OPTIONS?", "200", "C3"), ("C3", "Accept exists?", "C4", "D4"),
    ("C4", "Acceptable media type available?", "D4", "406"), ("D4", "Accept-Language exists?", "D5", "E5"),
    ("D5", "Acceptable language available?", "E5", "406"), ("E5", "Accept-Charset exists?", "E6", "F6"),
    ("E6", "Acceptable charset available?", "F6", "406"), ("F6", "Accept-Encoding exists?", "F7", "G7"),
    ("F7", "Acceptable encoding available?", "G7", "406"), ("G7", "Resource exists?", "G8", "H7"),
    ("G8", "If-Match exists?", "G9", "H10"), ("G9", "If-Match: * exists?", "H10", "G11"),
    ("G11", "ETag in If-Match?", "H10", "412"), ("H7", "If-Match: * exists?", "412", "I7"),
    ("H10", "If-Unmodified-Since exists?", "H11", "I12"),
    ("H11", "If-Unmodified-Since is a valid date?", "H12", "I12"),
    ("H12", "Last-Modified > If-Unmodified-Since?", "412", "I12"), ("I4", "Moved permanently?", "301", "P3"),
    ("I7", "PUT?", "I4", "K7"), ("I12", "If-None-Match exists?", "I13", "L13"),
    ("I13", "If-None-Match: * exists?", "J18", "K13"), ("J18", "GET or HEAD?", "304", "412"),
    ("K5", "Moved permanently?", "301", "L5"), ("K7", "Previously existed?", "K5", "L7"),
    ("K13", "ETag in If-None-Match?", "J18", "L13"), ("L5", "Moved temporarily?", "307", "M5"),
    ("L7", "POST?", "M7", "404"), ("L13", "If-Modified-Since exists?", "L14", "M16"),
    ("L14", "If-Modified-Since is a valid date?", "L15", "M16"), ("L15", "If-Modified-Since > now?", "M16", "L17"),
    ("L17", "Last-Modified > If-Modified-Since?", "M16", "304"), ("M5", "POST?", "N5", "410"),
    ("M7", "Server allows POST to missing resource?", "N11", "404"), ("M16", "DELETE?", "M20", "N16"),
    ("M20", "DELETE enacted?", "M20b", "500"), ("M20b", "Did the DELETE complete?", "O20", "202"),
    ("N5", "Server allows POST to missing resource?", "N11", "410"), ("N11", "Redirect?", "303", "P11"),
    ("N16", "POST?", "N11", "O16"), ("O14", "Conflict?", "409", "P11"), ("O16", "PUT?", "O14", "O18"),
    ("O18", "Multiple representations?", "300", "200"), ("O20", "Response includes an entity?", "O18", "204"),
    ("P3", "Conflict?", "409", "P11"), ("P11", "New resource?", "201", "O20"),
]
STATUS = {"200": "OK", "201": "Created", "202": "Accepted", "204": "No Content", "300": "Multiple Choices",
          "301": "Moved Permanently", "303": "See Other", "304": "Not Modified", "307": "Temporary Redirect",
          "400": "Bad Request", "401": "Unauthorized", "403": "Forbidden", "404": "Not Found",
          "405": "Method Not Allowed", "406": "Not Acceptable", "409": "Conflict", "410": "Gone",
          "412": "Precondition Failed", "413": "Request Entity Too Large", "414": "Request-URI Too Long",
          "415": "Unsupported Media Type", "500": "Internal Server Error", "501": "Not Implemented",
          "503": "Service Unavailable"}


def http_decision_flow():
    source = fetch(gh(WM_REPO, WM_COMMIT, "lib/webmachine/decision/flow.rb"))
    ids = {d[0] for d in DECISIONS}
    for decision, _, yes, no in DECISIONS:  # every decision is in the source, every target exists
        assert f"def {decision.lower()}\n" in source, decision
        assert all(t in ids or t in STATUS for t in (yes, no)), decision
    name = lambda t: f"{t} {STATUS[t]}" if t in STATUS else t
    table = "\n".join(f"{d} {q} Yes: {name(y)}. No: {name(n)}." for d, q, y, n in DECISIONS)
    nodes, edges = {}, []
    for decision, question, yes, no in DECISIONS:
        # the question's content words in order; small words may be left out or added
        small = r"(?:(?:is|a|an|the|there|any)\W+)*"
        content = [w for w in re.findall(r"[A-Za-z0-9*>-]+", question.lower()) if w not in ("is", "a", "an", "the")]
        words = (r"\W+" + small).join(re.escape(w) for w in content)
        nodes[decision] = {"all": [rf"{word(decision.lower())}|^\W*{small}{words}\W*$"], "decision": True}
        edges += [[decision, yes], [decision, no]]
    for code in sorted({t for _, _, y, n in DECISIONS for t in (y, n) if t in STATUS}):
        nodes[code] = {"all": [word(code)], "multi": True}
    return {
        "id": "http-decision-flow", "status": "fixed", "kind": "flowchart", "size": "large",
        "source": {"title": "webmachine's HTTP decision flow (v3), as implemented in webmachine-ruby",
                   "url": f"https://github.com/{WM_REPO}/blob/{WM_COMMIT}/lib/webmachine/decision/flow.rb",
                   "licence": "Apache-2.0",
                   "edits": f"the {len(DECISIONS)} decisions as a table: question, where yes leads, where no "
                            "leads; status codes with their names"},
        "turns": [{"prompt": "Draw this as a flowchart: each decision, and where yes and no lead. It's how a web "
                             "server decides how to answer an HTTP request, starting at B13.\n\n" + table,
                   "checklist": {"nodes": nodes, "edges": edges, "labelled_branches": [d[0] for d in DECISIONS]}}],
    }


BUILDERS = [pep_lifecycle, chinook_er, supabase_architecture, oauth_sequence, gdpr_mindmap, http_decision_flow]

if __name__ == "__main__":
    for build in BUILDERS:
        task = build()
        path = HERE / "tasks" / f"{task['id']}.json"
        path.write_text(json.dumps(task, indent=2, ensure_ascii=False) + "\n")
        words = sum(len(t["prompt"].split()) for t in task["turns"])
        print(f"{task['id']:24} {len(task['turns'])} turn(s), {words:5} words in prompts -> {path.relative_to(HERE.parent)}")
