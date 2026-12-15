"""
Run an agent by voice: a daily digest, deep research with citations, a watcher, or the task helper.

    "Mira, research how solid-state batteries work"
    "Mira, give me a digest for Karachi with AI and cricket news"
    "Mira, watch my Downloads folder and tell me when something new arrives"
    "Mira, every morning at 8 give me a digest for Karachi"      (schedules it)

The work is done by core/agents.py. The Agents page in Settings shows them and runs them too.
"""
PLUGIN = {
    "name": "run_agent",
    "description": (
        "Runs an agent that does a whole job: digest (a spoken daily briefing: today's tasks, news on "
        "topics, the weather), research (searches the web in several rounds and writes a cited report "
        "that is saved as a file), watch (watches a web address, a folder or a news topic and speaks up "
        "only when something changes; it remembers), or task (a careful helper that uses search, news, "
        "pages, project files and project tests to answer something). Use it for 'research...', "
        "'give me a digest', 'watch this folder / page / topic', 'find out whether...'. If the user says "
        "WHEN ('every morning at 8', 'every 30 minutes'), pass it in `when` and the agent is scheduled "
        "instead of run now. agent='list' tells what is available."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "agent": {"type": "STRING", "description": "digest, research, watch, task, or list"},
            "goal": {"type": "STRING", "description": "research: the question; task: what to find out; watch: what to watch"},
            "target": {"type": "STRING", "description": "watch: a web address, a folder path or a news topic"},
            "city": {"type": "STRING", "description": "digest: the city for the weather"},
            "topics": {"type": "STRING", "description": "digest: news topics, comma separated"},
            "project_path": {"type": "STRING", "description": "task: the project folder (empty = the last project)"},
            "when": {"type": "STRING", "description": "optional plain-English schedule, e.g. 'every day at 8am', 'every 30 minutes'"},
            "name": {"type": "STRING", "description": "optional short name when scheduling"},
        },
        "required": ["agent"],
    },
    "behavior": "NON_BLOCKING",
}


def run(parameters: dict, player=None, session_memory=None) -> str:
    from core import agents, scheduler
    p = parameters or {}
    name = str(p.get("agent") or "").lower().strip()
    if name in ("", "list"):
        return "Sir, I can run: " + "; ".join(f"{k} ({v['description'].split('.')[0].lower()})"
                                              for k, v in agents.AGENTS.items()) + "."
    if name not in agents.AGENTS:
        return f"Sir, I do not have an agent called '{name}'. I have: {', '.join(agents.AGENTS)}."
    goal = str(p.get("goal") or p.get("target") or "").strip()
    extra = {k: p[k] for k in ("city", "topics") if p.get(k)}
    when = str(p.get("when") or "").strip()
    if when:
        job, err = scheduler.add_job("agent", goal, when, name=str(p.get("name") or ""),
                                     project=str(p.get("project_path") or ""), agent=name, params=extra)
        if not job:
            return f"Sir, {err}"
        row = next(r for r in scheduler.table() if r["id"] == job["id"])
        return f"Sir, scheduled '{job['name']}': {row['when']}. Next time: {row['next_text']}."

    def progress(msg):
        print(f"[Agent] {msg}")
        if player:
            try:
                player.write_log(f"MIRA: {msg}")
            except Exception:
                pass
    params = dict(extra, goal=goal, target=goal)
    if p.get("project_path"):
        params["project"] = p["project_path"]
    res = agents.run_agent(name, params, {"progress": progress})
    return "Sir, " + res.text if res.ok else "Sir, " + res.text
