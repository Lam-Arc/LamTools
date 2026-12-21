"""Build Sunday desktop provider presets from a reviewed, pinned public models.dev export.

Run from the repo root: python scripts/generate-provider-directory.py path/to/api.json
No network, provider login, shell expansion, environment lookup or API key is involved.
Review ID moves, endpoints and supported protocol changes before advancing the pin.
"""
# user:“覆盖市面上已知的所有provider，可参考opencode有多少个供应商”+(每个公开 ID 均归类，按模型协议而不是名称或 SDK 数量计数。)
from __future__ import annotations

import argparse
import hashlib
import json
import re
from collections import Counter
from pathlib import Path
from urllib.parse import urlsplit

DATE = '2026-12-13'
SHA = '288fd220416e907cf0a70d70bd7c819838c121db269fd690aaceaca11dd752b6'
DEST = Path(__file__).resolve().parents[1] / 'core/ui/src/data/provider-directory.ts'
CURATED = {
    'anthropic': 'anthropic', 'commandcode': 'command-code', 'deepseek': 'deepseek',
    'openai': 'openai', 'opencode': 'opencode-zen', 'opencode-go': 'opencode-go',
    'zhipuai': 'zhipu', 'sambanova': 'sambanova-free',
}
EXCLUDED = {
    'azure-cognitive-services': 'alias:azure',
    'github-copilot': 'Copilot service token exchange and client integration',
    'gitlab': 'GitLab Duo context and request protocol',
    'perplexity': 'legacy Sonar models deprecated; use perplexity-agent',
}
# SDK-default or compatibility roots. Never import provider.env, arbitrary headers, redirects or credentials.
ROOTS = {
    'aihubmix': 'https://aihubmix.com/v1',
    'amazon-bedrock': 'https://bedrock-mantle.{AWS_REGION}.api.aws/openai/v1',
    'azure': 'https://{AZURE_RESOURCE_NAME}.openai.azure.com/openai/v1',
    'cerebras': 'https://api.cerebras.ai/v1',
    'cloudflare-ai-gateway': 'https://api.cloudflare.com/client/v4/accounts/{CLOUDFLARE_ACCOUNT_ID}/ai/v1',
    'cohere': 'https://api.cohere.ai/compatibility/v1',
    'deepinfra': 'https://api.deepinfra.com/v1/openai',
    'google': 'https://generativelanguage.googleapis.com/v1beta',
    'google-vertex': 'https://{GOOGLE_VERTEX_ENDPOINT}/v1/projects/{PROJECT}/locations/{LOCATION}/publishers/google',
    'groq': 'https://api.groq.com/openai/v1',
    'sap-ai-core': 'https://{SAP_AI_HOST}/v2/inference/deployments/{DEPLOYMENT_ID}',
    'watsonx': 'https://{REGION}.ml.cloud.ibm.com/ml/v1',
    'merge-gateway': 'https://api-gateway.merge.dev/v1/openai',
    'google-vertex-anthropic': 'https://{GOOGLE_VERTEX_ENDPOINT}/v1/projects/{PROJECT}/locations/{LOCATION}/publishers/anthropic',
    'mistral': 'https://api.mistral.ai/openai/v1',
    'qvac': 'http://127.0.0.1:11435/v1',
    'salad-cloud': 'https://ai.salad.cloud/v1',
    'togetherai': 'https://api.together.ai/v1',
    'venice': 'https://api.venice.ai/api/v1',
    'vercel': 'https://ai-gateway.vercel.sh/v1',
    'xai': 'https://api.x.ai/v1',
}
LABELS = {
    'google-vertex-anthropic': 'Vertex AI · Claude (access token)',
    'sap-ai-core': 'SAP AI Core · Responses (access token)', 'watsonx': 'IBM watsonx.ai · IAM (access token)',
    'xai': 'xAI / Grok', 'azure': 'Azure OpenAI v1', 'google': 'Google Gemini · Native',
    'google-vertex': 'Vertex AI · Gemini (access token)', 'groq': 'Groq · API',
    'openrouter': 'OpenRouter · API', 'amazon-bedrock': 'Amazon Bedrock · Mantle (API key)',
    'cloudflare-workers-ai': 'Cloudflare Workers AI · API',
}
CHAT = 'chat'
RESP = 'responses'
MSGS = 'messages'
GOOG = 'gemini'
SDK = {
    '@jerome-benoit/sap-ai-provider-v2': RESP, 'watsonx-ai-provider': CHAT,
    '@ai-sdk/google-vertex/anthropic': MSGS, 'merge-gateway-ai-sdk-provider': CHAT,
    '@ai-sdk/openai-compatible': CHAT, '@ai-sdk/anthropic': MSGS,
    '@ai-sdk/openai': RESP, '@ai-sdk/xai': RESP, '@ai-sdk/azure': RESP,
    '@ai-sdk/amazon-bedrock/mantle': RESP, '@ai-sdk/google': GOOG, '@ai-sdk/google-vertex': GOOG,
    **{name: CHAT for name in (
        '@ai-sdk/cerebras', '@ai-sdk/cohere', '@ai-sdk/deepinfra', '@ai-sdk/gateway', '@ai-sdk/groq',
        '@ai-sdk/mistral', '@ai-sdk/togetherai', '@aihubmix/ai-sdk-provider', '@openrouter/ai-sdk-provider',
        '@qvac/ai-sdk-provider', '@saladtechnologies-oss/ai-sdk-provider', 'ai-gateway-provider', 'venice-ai-sdk-provider',
    )},
}


def normalize(base: str) -> str:
    return base.replace('$' + '{', '{').rstrip('/')


def validate(base: str) -> None:
    probe = base.replace('{NEON_AI_GATEWAY_BASE_URL}', 'https://example.invalid')
    url = urlsplit(probe)
    if url.scheme != 'https' and not (url.scheme == 'http' and url.hostname in {'localhost', '127.0.0.1'}):
        raise ValueError(base)
    if not url.hostname or any(c in base for c in '@?#\\ \n\r\t') or '..' in url.path.split('/'):
        raise ValueError(base)


def resolve(key, provider, model, base):
    # An endpoint override may change the account, audience or URL prefix. Omit that model
    # instead of forwarding a user's credential to an unselected address or guessing a route.
    spec = model.get('provider', {})
    if spec.get('api') and normalize(spec['api']) != base:
        return None
    sdk = spec.get('npm', provider['npm'])
    # Scope SAP to GPT foundation-model deployments with the Responses interface.
    # A deployment's model/version must be enabled by its tenant; orchestration is a different wire.
    if key == 'sap-ai-core' and not model['id'].startswith('gpt-'):
        return None
    if key == 'amazon-bedrock' and sdk != '@ai-sdk/amazon-bedrock/mantle':
        return None
    if key in ('google', 'google-vertex') and (
        sdk not in ('@ai-sdk/google', '@ai-sdk/google-vertex') or not model['id'].startswith('gemini-')
    ):
        return None
    if sdk not in SDK:
        return None
    return {'completions': CHAT, 'responses': RESP}.get(spec.get('shape'), SDK[sdk])


def candidates(key, p, base):
    rows = []
    for ident, m in sorted(p['models'].items()):
        assert ident == m['id']
        if m.get('type') not in (None, 'chat') or m.get('status') == 'deprecated':
            continue
        modalities = m['modalities']
        if 'text' not in modalities['input'] or 'text' not in modalities['output']:
            continue
        if re.search(r'(^|[/.-])(embedding|rerank|moderation|prompt-guard|transcribe|realtime|image)([/.-]|$)', ident):
            continue
        wire = resolve(key, p, m, base)
        ctx, out = (m['limit'].get(f, 0) for f in ('context', 'output'))
        if not wire or ctx < 1 or out < 2:
            continue
        inputs = [x for x in ('text', 'image') if x in modalities['input']]
        rows.append([ident, m['name'], ctx, out, inputs, bool(m.get('reasoning')), wire, bool(m['tool_call'])])
    # Keep the full reviewed model set for exact lookup; install only representative models.
    rows.sort(key=lambda x: (x[7], p['models'][x[0]].get('status') != 'beta',
                             p['models'][x[0]].get('release_date', ''), x[2]), reverse=True)
    if not rows:
        return []
    # Prefer a usable tool model of each wire family, then fill common models. No model names are guessed.
    starters = {}
    for row in rows:
        starters.setdefault(row[6], row)
    return list(starters.values()) + [row for row in rows if row != starters[row[6]]]


# user:“优选一些模型启用，其他默认不启用”+(精选只是新连接的种子，不删目录；测试覆盖协议与默认选谁互不耦合。)
# These are product preferences for general-purpose families, not a claim about
# live prices or independently measured performance. Only use upstream metadata.
DAILY = ('deepseek-flash', 'glm-flash', 'gemini-flash', 'gpt-luna', 'qwen-flash',
         'claude-haiku', 'minimax-m-flash', 'mimo-flash', 'gpt-mini', 'mistral-small')
ALTERNATE = ('claude-sonnet', 'gpt-sol', 'glm', 'qwen-max', 'minimax-m', 'kimi-pro',
             'grok', 'gemini', 'gemini-pro', 'deepseek-pro', 'mistral-large', 'gpt-oss')
SPECIAL = re.compile(
    r'(?:^|[^a-z0-9])(?:preview|beta|alpha|experimental|exp|audio|speech|ocr|legal|'
    r'guard|safeguard|moderation|translat(?:ion|e)|mt|search|robotics|computer-use|'
    r'deep-research|transcribe|tts|diffusion|uncensored|abliterated|rerank|realtime)(?:$|[^a-z0-9])', re.I,
)


def suggested_ids(key, provider, entries):
    eligible = []
    for ident, _, ctx, out, inputs, reasoning, _, tools in entries:
        m = provider['models'][ident]
        family = m.get('family') or ''
        if (not tools or ctx < 16_384 or out < 4_096 or m.get('status') not in (None, 'active')
                or SPECIAL.search(f"{ident} {family} {m['name']}")):
            continue
        # Tie-breaks use published fields; date/ID are independent of dictionary order.
        # Prefer canonical routing IDs over timed snapshots and premium aliases.
        standard = not re.search(r'(?::tee|:nitro|:floor|[.-]prime|[.-]highspeed|[.-]latest|flashx|[-@]20\d{6}|-\d{4})$', ident, re.I)
        eligible.append((family, standard, reasoning, 'image' in inputs, ctx >= 128_000, m.get('release_date', ''), ident))
    if not eligible:
        return []

    def pick(pool, order):
        def rank(row):
            family, *quality = row
            return (len(order) - order.index(family) if family in order else 0, *quality)
        return max(pool, key=rank)

    first = pick(eligible, DAILY + ALTERNATE)
    # Do not auto-enable a second alias, older release, or arbitrary fallback.
    other = [row for row in eligible if row[0] != first[0] and row[0] in ALTERNATE]
    if not other or key == 'sap-ai-core':
        return [first[-1]]
    return [first[-1], pick(other, ALTERNATE)[-1]]


def build(data):
    if not set(CURATED).isdisjoint(EXCLUDED) or not (set(EXCLUDED) | set(CURATED)) <= set(data):
        raise ValueError('Review removed providers before updating the catalog')
    rows = []
    for k, p in sorted(data.items()):
        if k in CURATED or k in EXCLUDED:
            continue
        assert k == p['id'] and re.fullmatch('[a-z0-9.-]+', k), k
        base = normalize(ROOTS.get(k) or p.get('api') or '')
        validate(base)
        if not p['doc'].startswith('https://'):
            raise ValueError(k)
        # Azure resolves a user-specified deployment, not a public model ID.
        items = [] if k == 'azure' else candidates(k, p, base)
        if not items and k != 'azure':
            raise ValueError(f'No safe supported chat model for {k}; classify explicitly')
        route = items[0][6] if items else RESP
        rows.append([k, LABELS.get(k, p['name']), base, p['doc'], route, items])
    return rows


def encode(value):
    return json.dumps(value, ensure_ascii=False, separators=(',', ':'))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('snapshot', type=Path)
    parser.add_argument('--check', action='store_true')
    options = parser.parse_args()
    raw = options.snapshot.read_bytes()
    if hashlib.sha256(raw).hexdigest() != SHA:
        raise SystemExit('Not the pinned https://models.dev/api.json; review and re-pin the export first.')
    data = json.loads(raw)
    rows = build(data)
    starters = {k: suggested_ids(k, data[k], items) for k, *_, items in rows}
    result = """// Generated by scripts/generate-provider-directory.py. Do not hand-edit.
// Source https://models.dev/api.json · MIT · see provider-directory.LICENSE.txt.
export type DirectoryWire = 'chat' | 'responses' | 'gemini' | 'messages'
export type DirectoryModel = [id: string, label: string, context: number, output: number, input: string[], reasoning: boolean, wire: DirectoryWire, tools: boolean]
export type DirectoryRow = [id: string, name: string, base: string, docs: string, wire: DirectoryWire, models: DirectoryModel[]]
export const directorySnapshot: {
  date: string, sha256: string, curated: Record<string, string>, excluded: Record<string, string>,
  starters: Record<string, string[]>, rows: DirectoryRow[]
} = {
"""
    result += f"  date: '{DATE}', sha256: '{SHA}',\n  curated: {encode(CURATED)},\n  excluded: {encode(EXCLUDED)},\n  starters: {{\n"
    result += ''.join(f'    {encode(k)}: {encode(ids)},\n' for k, ids in starters.items()) + '  },\n  rows: [\n'
    result += ''.join('    ' + encode(r) + ',\n' for r in rows) + '  ],\n}\n'
    if options.check:
        if DEST.read_text('utf8') != result:
            raise SystemExit('Generated catalog drift')
    else:
        DEST.write_bytes(result.encode())
    print(len(data), 'entries:', len(rows), 'directory +', len(CURATED), 'curated +', len(EXCLUDED), 'excluded')
    print(Counter(row[6] for provider in rows for row in provider[5]))


if __name__ == '__main__':
    main()
