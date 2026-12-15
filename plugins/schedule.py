"""
Schedule tasks by voice: "every day at 8 remind me to stretch", "every Monday ask the AI for
three AI news headlines", "every weekday at 9 run my project's tests".

The work is done by core/scheduler.py (and the Schedule page in Settings shows the list).
"""
PLUGIN = {
    "name": "schedule_task",
    "description": (
        "Manage tasks that repeat or run later and can DO something: remind the user, ask the AI "
        "(optionally with a web search) and tell the answer, or run the user's project tests. "
        "Use it for 'every day at 8...', 'every Monday...', 'every 2 hours...', 'tomorrow at 7 pm "
        "tell me...'. action: add, list, remove, pause, resume or run_now. `when` must be plain "
        "English like 'every day at 8am', 'every Monday at 9:30', 'weekdays at 7', 'every 2 hours', "
        "'in 10 minutes', 'tomorrow at 7pm'. For one simple alarm ('remind me in 5 minutes') the "
        "reminder tool is enough."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "description": "add, list, remove, pause, resume or run_now"},
            "kind": {"type": "STRING", "description": "for add: remind (say a message), ask (ask the AI), tests (run project tests)"},
            "text": {"type": "STRING", "description": "for add: the message to say, or the question to ask"},
            "when": {"type": "STRING", "description": "for add: plain English schedule, e.g. 'every day at 8am'"},
            "name": {"type": "STRING", "description": "short name; also how to find the task later (remove/pause/resume/run_now)"},
            "project_path": {"type": "STRING", "description": "for kind tests: the project folder (empty = the last project)"},
            "web": {"type": "BOOLEAN", "description": "for kind ask: true to use a fresh web search (news, prices, weather)"},
        },
        "required": ["action"],
    },
}


def run(parameters: dict, player=None, session_memory=None) -> str:
    from core import scheduler as sch
    p = parameters or {}
    action = str(p.get("action") or "add").lower().strip()
    name = str(p.get("name") or "").strip()
    try:
        if action == "add":
            job, err = sch.add_job(str(p.get("kind") or "remind"), str(p.get("text") or ""),
                                   str(p.get("when") or ""), name=name,
                                   project=str(p.get("project_path") or ""), web=bool(p.get("web")))
            if not job:
                return f"Sir, {err}"
            row = next(r for r in sch.table() if r["id"] == job["id"])
            return f"Sir, scheduled '{job['name']}': {row['when']}. Next time: {row['next_text']}."
        if action == "list":
            rows = sch.table()
            if not rows:
                return "Sir, you have no scheduled tasks."
            parts = [f"{r['name']} ({r['when']}, next {r['next_text']})" for r in rows[:6]]
            more = f" and {len(rows) - 6} more" if len(rows) > 6 else ""
            return f"Sir, you have {len(rows)} scheduled task(s): " + "; ".join(parts) + more + "."
        if not name:
            return "Sir, tell me which task."
        if action == "remove":
            got = sch.remove_job(name)
            return f"Sir, removed '{got}'." if got else f"Sir, I could not find a task called '{name}'."
        if action in ("pause", "resume"):
            got = sch.set_enabled(name, action == "resume")
            return (f"Sir, {action}d '{got}'." if got else f"Sir, I could not find a task called '{name}'.")
        if action == "run_now":
            res = sch.run_now(name)
            if not res:
                return f"Sir, I could not find a task called '{name}'."
            return f"Sir, ran '{res[0]}': {res[2]}"
        return "Sir, I can add, list, remove, pause, resume or run a scheduled task."
    except Exception as e:
        return f"Sir, the scheduler had a problem: {type(e).__name__}: {str(e)[:100]}"
