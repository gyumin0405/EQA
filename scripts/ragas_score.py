"""Week 14: score collected answers with RAGAS's four metrics. Runs in the eval venv:

    .venv-eval\\Scripts\\python.exe -X utf8 scripts\\ragas_score.py <label> [repeats]

Judge: openai/gpt-4.1-mini through OpenRouter (OPENROUTER_API_KEY_B), temperature 0 - a different
model from the curator (DeepSeek), the same judge for every round. Embeddings for answer
relevancy: the app's own local multilingual E5 (nothing sent out). Each case is scored `repeats`
times and averaged, because the judge is not deterministic. Writes docs/week14/<label>.scores.json.
"""
import json
import math
import statistics
import sys
from pathlib import Path

from langchain_openai import ChatOpenAI
from ragas import EvaluationDataset, RunConfig, evaluate
from ragas.embeddings import BaseRagasEmbeddings
from ragas.llms import LangchainLLMWrapper
from ragas.metrics import AnswerRelevancy, Faithfulness, LLMContextPrecisionWithReference, LLMContextRecall

ROOT = Path(__file__).resolve().parents[1]
LABEL = sys.argv[1] if len(sys.argv) > 1 else 'baseline'
REPEATS = int(sys.argv[2]) if len(sys.argv) > 2 and sys.argv[2].isdigit() else 2
JUDGE = 'openai/gpt-4.1-mini'
METRICS = ['faithfulness', 'answer_relevancy', 'llm_context_precision_with_reference', 'context_recall']


def secret(name):
    for line in (ROOT / '.env').read_text(encoding='utf-8').splitlines():
        key, _, value = line.partition('=')
        if key.strip() == name:
            return value.strip()


class E5(BaseRagasEmbeddings):
    def __init__(self):
        super().__init__()
        from sentence_transformers import SentenceTransformer
        self.model = "multilingual-e5-small"
        self.st = SentenceTransformer('intfloat/multilingual-e5-small',
                                         revision='614241f622f53c4eeff9890bdc4f31cfecc418b3', device='cpu',
                                         local_files_only=True, cache_folder=str(ROOT / 'data' / 'embedding-cache'))

    def embed_query(self, text):
        return self.st.encode('query: ' + text, normalize_embeddings=True).tolist()

    def embed_documents(self, texts):
        return [v.tolist() for v in self.st.encode(['query: ' + t for t in texts], normalize_embeddings=True)]

    async def aembed_query(self, text):
        return self.embed_query(text)

    async def aembed_documents(self, texts):
        return self.embed_documents(texts)


def main():
    rows = json.loads((ROOT / 'docs' / 'week14' / ('%s.answers.json' % LABEL)).read_text(encoding='utf-8'))
    data = EvaluationDataset.from_list([{
        'user_input': r['question'], 'response': r['response'] or '(답 없음)',
        'retrieved_contexts': r['contexts'] or ['(검색 결과 없음)'], 'reference': r['reference']} for r in rows])
    judge = LangchainLLMWrapper(ChatOpenAI(model=JUDGE, base_url='https://openrouter.ai/api/v1',
                                           api_key=secret('OPENROUTER_API_KEY_B'), temperature=0, timeout=120))
    runs = []
    for n in range(REPEATS):
        result = evaluate(data, metrics=[Faithfulness(), AnswerRelevancy(), LLMContextPrecisionWithReference(),
                                         LLMContextRecall()], llm=judge, embeddings=E5(),
                          run_config=RunConfig(max_workers=12, timeout=900, max_retries=6), show_progress=False)
        runs.append(result.to_pandas()[METRICS].to_dict('records'))
        print('run', n + 1, 'done', flush=True)
    cases = []
    for i, r in enumerate(rows):
        scores = {}
        for m in METRICS:
            values = [run[i][m] for run in runs if run[i][m] is not None and not math.isnan(run[i][m])]
            scores[m] = round(statistics.mean(values), 3) if values else None
        cases.append({'id': r['id'], 'category': r['category'], 'question': r['question'], **scores,
                      'runs': [{m: run[i][m] for m in METRICS} for run in runs]})
    summary = {}
    for m in METRICS:
        values = [c[m] for c in cases if c[m] is not None]
        summary[m] = round(statistics.mean(values), 3) if values else None
    out = {'label': LABEL, 'judge': JUDGE, 'repeats': REPEATS, 'summary': summary, 'cases': cases}
    (ROOT / 'docs' / 'week14' / ('%s.scores.json' % LABEL)).write_text(
        json.dumps(out, ensure_ascii=False, indent=1, default=str), encoding='utf-8')
    print(json.dumps(summary, ensure_ascii=False))
    for c in cases:
        print('%s  F=%s AR=%s CP=%s CR=%s  %s' % (c['id'], *(c[m] for m in METRICS), c['question']))


if __name__ == '__main__':
    main()
