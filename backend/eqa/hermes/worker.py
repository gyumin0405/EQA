"""Runs ONE Hermes agent in-process and reports events as JSON lines on stdout.

Started by the app's RunManager (one subprocess per run) under Hermes's own interpreter and
environment, so it must not import `eqa`; it reaches the app only through the `eqa` MCP server.
Job JSON file (argv[1]; a file, not stdin, because Hermes may relaunch the process once): {"role": "scout"|"curator"|"taste", "prompt": str, "history": [...]?, "max_iterations": int?}
Stop = the parent ends the process.
"""
import json
import os
import sys
import time

# Hermes and its libraries print freely; keep the real stdout for our event lines only.
EVENTS = os.fdopen(os.dup(sys.stdout.fileno()), 'w', encoding='utf-8', buffering=1)
sys.stdout = sys.stderr

ROLES = {
    # Role boundaries live here, in code: what each agent may touch.
    # Phase 0: a SeMA learn needed more than 80 iterations.
    'scout': {'toolsets': ['browser', 'web', 'skills', 'file', 'terminal', 'mcp-eqa'], 'max_iterations': 120,
              'mcp': ['eqa']},
    # Read-only: the curator MCP server has no saving, judging or skill tools.
    'curator': {'toolsets': ['mcp-curator'], 'max_iterations': 15, 'mcp': ['curator']},
    # Reads taste records and proposes a summary; the app checks it. No access to records' writes.
    'taste': {'toolsets': ['mcp-taste'], 'max_iterations': 14, 'mcp': ['taste']},
}
STARTED = time.monotonic()


def emit(event, **fields):
    EVENTS.write(json.dumps({'t': round(time.monotonic() - STARTED, 2), 'event': event, **fields},
                            ensure_ascii=False, default=str) + '\n')


def on_tool(event_type, tool_name=None, preview=None, args=None, **kwargs):
    if event_type == 'tool.started':
        emit('tool.started', tool=tool_name, preview=(preview or '')[:200],
             args=json.dumps(args, ensure_ascii=False, default=str)[:300] if args else None)
    elif event_type == 'tool.completed':
        emit('tool.completed', tool=tool_name, duration=kwargs.get('duration'),
             error=bool(kwargs.get('is_error') or kwargs.get('error')),
             result=str(kwargs.get('result') or '')[:300])
        if TRACE:
            # The full result, for evaluation (what the curator actually read): <run>.tools.jsonl.
            with open(TRACE, 'a', encoding='utf-8') as f:
                f.write(json.dumps({'tool': tool_name, 'result': str(kwargs.get('result') or '')},
                                   ensure_ascii=False) + '\n')


TRACE = None


def main():
    global TRACE
    job = json.loads(open(sys.argv[1], encoding='utf-8').read())
    role = ROLES[job['role']]
    if job['role'] == 'curator':
        TRACE = sys.argv[1].replace('.job.json', '.tools.jsonl')
    from hermes_cli.runtime_provider import resolve_runtime_provider
    from run_agent import AIAgent
    from tools.mcp_tool_discovery import discover_mcp_tools

    mcp = discover_mcp_tools(allowed_mcp_names=role['mcp'])
    runtime = resolve_runtime_provider()
    model = job.get('model') or runtime.get('model') or _configured_model()
    emit('run.started', role=job['role'], model=model, mcp_tools=len(mcp), toolsets=role['toolsets'])
    agent = AIAgent(
        model=model,
        api_key=os.environ.get('DEPLOY_API_KEY') or runtime.get('api_key'), base_url=runtime.get('base_url'), provider=runtime.get('provider'),
        api_mode=runtime.get('api_mode'),
        enabled_toolsets=role['toolsets'],
        max_iterations=job.get('max_iterations') or role['max_iterations'],
        quiet_mode=True, skip_memory=True, skip_context_files=True,
        ephemeral_system_prompt=job.get('system'),
        tool_progress_callback=on_tool,
    )
    result = agent.run_conversation(user_message=job['prompt'], conversation_history=job.get('history'),
                                    task_id=job.get('task_id'))
    calls = sum(len(m.get('tool_calls') or []) for m in result.get('messages', []) if isinstance(m, dict))
    usage = {k: getattr(agent, 'session_' + k, None) for k in (
        'input_tokens', 'output_tokens', 'cache_read_tokens', 'total_tokens', 'estimated_cost_usd')}
    emit('run.completed', final_response=result.get('final_response'), tool_calls=calls,
         messages=len(result.get('messages', [])), usage=usage)


def _configured_model():
    from hermes_cli.runtime_provider import _get_model_config
    return (_get_model_config().get('default') or '').strip()


if __name__ == '__main__':
    try:
        main()
    except BaseException as exc:
        emit('run.failed', error=type(exc).__name__, detail=str(exc)[:500])
        raise
