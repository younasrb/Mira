"""Stop the coding task that Mira is currently working on."""
PLUGIN = {
    "name": "code_stop",
    "description": ("Stops the coding task Mira is working on right now (code_task). Use when the "
                    "user says stop, cancel or enough while a coding task is running."),
    "parameters": {"type": "OBJECT", "properties": {}, "required": []},
}


def run(parameters: dict, player=None, session_memory=None) -> str:
    from core import coder_state
    if not coder_state.RUNNING.locked():
        return "Sir, no coding task is running."
    coder_state.CANCEL.set()
    return "Sir, stopping the coding task after the current step. Say undo to revert any changes."
