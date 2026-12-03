"""Week 14: the claims RAGAS's faithfulness judge found unsupported, per answer, before and after.

    .venv-eval\\Scripts\\python.exe -X utf8 scripts\\ragas_claims.py baseline improved

Uses the Faithfulness metric's own two steps (split the answer into statements, then judge each
against the contexts) so the list matches what the score counts. Writes docs/week14/claims.json.
"""
import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from langchain_openai import ChatOpenAI  # noqa: E402
from ragas.dataset_schema import SingleTurnSample  # noqa: E402
from ragas.llms import LangchainLLMWrapper  # noqa: E402
from ragas.metrics import Faithfulness  # noqa: E402

from ragas_score import JUDGE, ROOT, secret  # noqa: E402


async def claims(metric, row):
    sample = SingleTurnSample(user_input=row['question'], response=row['response'],
                              retrieved_contexts=row['contexts'])
    statements = await metric._create_statements(sample.to_dict(), callbacks=None)
    statements = statements.statements
    if not statements:
        return []
    verdicts = await metric._create_verdicts(sample.to_dict(), statements, callbacks=None)
    return [{'statement': v.statement, 'supported': bool(v.verdict), 'reason': v.reason}
            for v in verdicts.statements]


async def main():
    judge = LangchainLLMWrapper(ChatOpenAI(model=JUDGE, base_url='https://openrouter.ai/api/v1',
                                           api_key=secret('OPENROUTER_API_KEY_B'), temperature=0, timeout=300))
    metric = Faithfulness(llm=judge)
    out = {}
    for label in sys.argv[1:]:
        rows = json.loads((ROOT / 'docs' / 'week14' / ('%s.answers.json' % label)).read_text(encoding='utf-8'))
        results = await asyncio.gather(*[claims(metric, r) for r in rows])
        out[label] = [{'id': r['id'], 'claims': c} for r, c in zip(rows, results)]
        total = sum(len(c) for c in results)
        bad = sum(1 for c in results for x in c if not x['supported'])
        print(label, 'claims', total, 'unsupported', bad)
    (ROOT / 'docs' / 'week14' / 'claims.json').write_text(json.dumps(out, ensure_ascii=False, indent=1),
                                                         encoding='utf-8')


if __name__ == '__main__':
    asyncio.run(main())
