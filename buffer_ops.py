#!/usr/bin/env python3
"""Containment controls for the Buffer queue (manual runs only).
status: what is queued, on which channels, pause state, recent sends.
hold:   move scheduled LinkedIn posts to draft. Reversible.
hold-all: same for every channel (if the key is being abused).
release: put held drafts back: POSTS="id=2026-12-27T14:00:00.000Z,..."
drill:  hold + release a throwaway post 30 days out, then delete it.
This repo is public, so print no account details and no key labels."""
import json, os, sys, urllib.request
from datetime import datetime, timedelta, timezone

T = os.environ.get("BUFFER_TOKEN", "").strip()
CHANNEL = "674824ad9be8e4e2b7d87b86"


def http(url, token, payload=None):
    req = urllib.request.Request(url, data=json.dumps(payload).encode() if payload else None,
        headers={"Content-Type": "application/json", "Authorization": "Bearer " + token,
                 "User-Agent": "artispreneur-ops"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(r.read().decode())


def gql(q, v=None):
    r = http("https://api.buffer.com/graphql", T, {"query": q, "variables": v or {}})
    if r.get("errors"):
        raise RuntimeError(json.dumps([e.get("message") for e in r["errors"]])[:400])
    return r["data"]


def orgs():
    return [o["id"] for o in gql("{account{organizations{id}}}")["account"]["organizations"]]


def channels(org):
    return gql("query($i:ChannelsInput!){channels(input:$i){id service name isQueuePaused}}",
               {"i": {"organizationId": org}})["channels"]


def posts(org, statuses, direction="asc"):
    q = """query($i:PostsInput!){posts(first:40,input:$i){edges{node{id status dueAt channelId text}}}}"""
    i = {"organizationId": org, "filter": {"status": statuses},
         "sort": [{"field": "dueAt", "direction": direction}]}
    return [e["node"] for e in gql(q, {"i": i})["posts"]["edges"]]


def show(p, names):
    print(f"  {p['status']:9} {p['dueAt']} {names.get(p['channelId'], p['channelId'])} {p['id']} | "
          + " ".join(p["text"].split())[:60])


def status():
    for n, org in enumerate(orgs()):
        ch = channels(org)
        names = {c["id"]: c["service"] for c in ch}
        print(f"org {n + 1}: " + ", ".join(f"{c['service']}:{c['name']} paused={c['isQueuePaused']}" for c in ch))
        for label, st, d in (("scheduled", ["scheduled"], "asc"), ("drafts", ["draft"], "asc"),
                             ("recent sent", ["sent"], "desc"), ("failed", ["error"], "desc")):
            ps = posts(org, st, d)
            print(f" {label}: {len(ps)}")
            for p in ps[:12]:
                show(p, names)
    key = os.environ.get("OPENROUTER_KEY", "").strip()
    try:
        d = http("https://openrouter.ai/api/v1/key", key)["data"]
        print("openrouter key: active;", json.dumps({k: d.get(k) for k in (
            "is_free_tier", "is_management_key", "is_provisioning_key", "limit", "limit_remaining",
            "usage", "usage_daily", "usage_monthly", "expires_at")}))
    except Exception as e:
        print("openrouter key check failed:", str(e)[:100])


EDIT = """mutation($i:EditPostInput!){editPost(input:$i){__typename
 ... on PostActionSuccess{post{id status dueAt}} ... on MutationError{message}}}"""


def edit(inp):
    r = gql(EDIT, {"i": inp})["editPost"]
    if r["__typename"] != "PostActionSuccess":
        raise RuntimeError(r["__typename"] + ": " + r.get("message", ""))
    p = r["post"]
    print(f"  {p['id']} -> {p['status']} {p['dueAt']}")


def hold_one(pid):
    edit({"id": pid, "saveToDraft": True})


def release_one(pid, due):
    edit({"id": pid, "saveToDraft": False, "mode": "customScheduled",
          "schedulingType": "automatic", "dueAt": due})


def drill():
    due = (datetime.now(timezone.utc) + timedelta(days=30)).strftime("%Y-%m-%dT%H:00:00.000Z")
    r = gql("""mutation($i:CreatePostInput!){createPost(input:$i){__typename
      ... on PostActionSuccess{post{id}} ... on MutationError{message}}}""",
      {"i": {"channelId": CHANNEL, "text": "Internal hold test, do not publish.", "mode": "customScheduled",
             "schedulingType": "automatic", "dueAt": due, "assets": []}})["createPost"]
    if r["__typename"] != "PostActionSuccess":
        raise RuntimeError(r.get("message", r["__typename"]))
    pid = r["post"]["id"]
    try:
        hold_one(pid)
        release_one(pid, due)
        hold_one(pid)
    finally:
        d = gql("""mutation($i:DeletePostInput!){deletePost(input:$i){__typename
          ... on MutationError{message}}}""", {"i": {"id": pid}})["deletePost"]
        print("  test post delete:", d["__typename"])


if __name__ == "__main__":
    action = os.environ.get("ACTION", "status")
    if action in ("hold", "hold-all"):
        for org in orgs():
            for p in posts(org, ["scheduled"]):
                if action == "hold" and p["channelId"] != CHANNEL:
                    continue
                print("holding", p["id"], p["dueAt"])
                hold_one(p["id"])
    elif action == "release":
        for pair in filter(None, os.environ.get("POSTS", "").split(",")):
            release_one(*pair.strip().split("=", 1))
    elif action == "drill":
        drill()
    status()
