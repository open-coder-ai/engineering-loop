"""Table-driven tests of what the ai pack's selection picks and misses, from made-up changes to files."""
import sys
import unittest

from helpers import SCRIPTS, RepoCase, write

sys.path.insert(0, SCRIPTS)
import select_checks  # noqa: E402

BASE = "__base"

# A change with no model call: it must not pick ai, except the cases in FALSE_PICKS.
NO_MODEL = {
    'ai.py air intake': {'ai.py': 'def air_intake(): return 1\n'},
    'input prompt': {'cli.py': 'x = input("prompt> ")\n'},
    'django model': {'models.py': 'from django.db import models\nclass User(models.Model):\n    name=models.CharField(max_length=3)\n'},
    'sqlalchemy model': {'db.py': 'from sqlalchemy.orm import declarative_base\nclass Model(Base): pass\n'},
    'token auth': {'svc.py': 'def refresh_token(token):\n    return token.strip()\n'},
    'shell completion': {'complete.sh': '_completion() { COMPREPLY=(); }\ncomplete -F _completion mycli\n'},
    'font embedding': {'pdf.py': 'def embed_fonts(pdf): pdf.embedding = True\n'},
    'user-agent': {'http.py': "headers = {'User-Agent': 'agent/1.0'}\nuser_agent = 'x'\n"},
    'openai in comment': {'a.py': '# we used to use openai here; see anthropic docs\nx=1\n'},
    'openai in docs md': {'docs/x.md': 'import openai\nclient.chat.completions.create(\n'},
    'openai in README': {'README.md': 'import anthropic\napi.openai.com\n'},
    'requirements transformers': {'requirements.txt': 'transformers==4.0\ntorch\n'},
    'test string llm': {'tests/t.py': 'def test_x():\n    assert "LLM" in "an LLM is here"\n'},
    'chat.completions word': {'a.py': '# docs about completions\ncompletions = []\nx.completions.append(1)\n'},
    'responses.create foo': {'a.py': 'r = db.responses.create(1)\n'},
    'generate_content cms': {'cms.py': 'page.generate_content()\n'},
    'generateContent js': {'cms.js': 'site.generateContent(posts)\n'},
    'import ollama-like local pkg': {'a.py': 'import ollamaish_utils\nfrom coherent import x\n'},
    'from cohere-like js': {'a.js': 'import x from \'cohere-table\'\nimport y from "openai-docs-helper"\n'},
    'langchain word in prose py': {'a.py': 'import langsmith_client_stub\nlangchainer = 1\n'},
    'ai in js name': {'ai.js': 'const air = 1\n'},
    'openai url in docs txt string': {'notes.txt': 'see https://api.openai.com/docs\n'},
    'evals folder in unrelated': {'evals/x.sh': 'echo hi\n'},
    'prompts dir in CLI': {'prompts/shell.sh': "PS1='$ '\n"},
    'evaluations in finance': {'evaluations/q3.csv': 'a,b\n'},
    'generativelanguage in cfg': {'conf.json': '{"note":"generativelanguage.googleapis.com is blocked in firewall"}\n'},
    'from google import genai-like': {'a.py': 'from google import auth\n'},
    'vertexai pkg import in infra tf': {'x.tf': '# import vertexai\n'},
    'gem prompt.md': {'design.prompt.md': '# Design prompt for UI mock\n'},
}

# A change that uses a model: it must pick ai, except the cases in MISSES.
MODEL = {
    'anthropic py': {'a.py': 'import anthropic\nc=anthropic.Anthropic()\n'},
    'openai py': {'a.py': 'from openai import OpenAI\n'},
    'google genai': {'a.py': 'from google import genai\n'},
    'google.generativeai': {'a.py': 'import google.generativeai as g\n'},
    'bedrock runtime': {'a.py': "import boto3\nc=boto3.client('bedrock-runtime')\nc.invoke_model(modelId='x',body='{}')\n"},
    'bedrock converse': {'a.py': 'c.converse(modelId=m, messages=[])\n'},
    'cohere': {'a.py': 'import cohere\nco=cohere.Client()\n'},
    'mistral': {'a.py': 'from mistralai import Mistral\n'},
    'mistral new': {'a.py': 'from mistralai.client import MistralClient\n'},
    'ollama': {'a.py': "import ollama\nollama.chat(model='x')\n"},
    'langchain': {'a.py': 'from langchain_openai import ChatOpenAI\n'},
    'langchain core': {'a.py': 'from langchain.chains import LLMChain\n'},
    'llama-index': {'a.py': 'from llama_index.core import VectorStoreIndex\n'},
    'litellm': {'a.py': "import litellm\nlitellm.completion(model='x')\n"},
    'raw /v1/messages': {'a.py': "requests.post(base+'/v1/messages', json=body)\n"},
    'raw /v1/chat/completions': {'a.sh': 'curl $HOST/v1/chat/completions -d @b.json\n'},
    'raw api.anthropic': {'a.py': "URL='https://api.anthropic.com/v1/messages'\n"},
    '@anthropic-ai/sdk ts': {'a.ts': "import Anthropic from '@anthropic-ai/sdk';\n"},
    'openai ts': {'a.ts': "import OpenAI from 'openai';\n"},
    'require openai': {'a.js': "const OpenAI = require('openai');\n"},
    'ai-sdk': {'a.ts': "import { generateText } from 'ai';\n"},
    'messages.create': {'a.py': 'resp = client.messages.create(model=m, max_tokens=5, messages=[])\n'},
    'completions.create': {'a.py': "client.completions.create(model=m, prompt='x')\n"},
    'prompt template file': {'prompts/summarize.txt': 'Summarize: {text}\n'},
    'prompt.md': {'summarize.prompt.md': 'Summarize\n'},
    'jinja prompt': {'templates/prompt.j2': 'You are a helper\n'},
    'go anthropic': {'main.go': 'import "github.com/anthropics/anthropic-sdk-go"\n'},
    'java': {'A.java': 'import com.anthropic.client.AnthropicClient;\n'},
    'ollama url': {'a.py': "requests.post('http://localhost:11434/api/generate', json=b)\n"},
    'hf pipeline': {'a.py': "from transformers import pipeline\ngen = pipeline('text-generation')\n"},
    'dependency add anthropic': {'requirements.txt': 'anthropic==1.0\n'},
    'package.json sdk': {'package.json': '{"dependencies":{"@anthropic-ai/sdk":"^1"}}\n'},
    'import removed': {'a.py': 'x=1\n', '__base': {'a.py': 'import anthropic\n'}},
    'evals dir': {'evals/cases.jsonl': '{}\n'},
    'azure openai': {'a.py': 'from openai import AzureOpenAI\n'},
    'google vertex': {'a.py': 'import vertexai\nfrom vertexai.generative_models import GenerativeModel\n'},
    'groq': {'a.py': 'from groq import Groq\n'},
    'gemini js': {'a.js': "import {GoogleGenerativeAI} from '@google/generative-ai'\n"},
}

# Accepted, and why: a prompt-named markdown file is a prompt as far as a path can tell.
FALSE_PICKS = {"gem prompt.md"}
# Accepted, and why: a call name an SMS or mail client shares, a call too generic to match alone, and a manifest line
# (the dependencies pack covers a new SDK). Naming ai on the task's Checks line selects the pack for these.
MISSES = {"bedrock converse", "messages.create", "completions.create", "dependency add anthropic", "package.json sdk"}


class AiSelection(RepoCase):
    """Each case is one change in its own folder of one repository; the diff is read as the loop reads it."""

    def picked(self, index, files):
        """Return whether the ai area is picked for a change to these files, after committing any earlier version."""
        files = dict(files)
        earlier = files.pop(BASE, None)
        folder = f"case{index}/"
        if earlier:
            for name, text in earlier.items():
                write(self.repo, folder + name, text)
            self.commit("earlier")
        for name, text in files.items():
            write(self.repo, folder + name, text)
        areas = select_checks.load_areas(select_checks.AREAS_FILE)
        found = select_checks.areas_of_diff(areas, self.repo, "HEAD", None)
        self.commit("case")
        return "ai" in found

    def test_the_cases_not_using_a_model_pick_ai_only_where_accepted(self):
        picks = {name for index, (name, files) in enumerate(NO_MODEL.items()) if self.picked(index, files)}
        self.assertEqual(picks, FALSE_PICKS)
        self.assertEqual((len(picks), len(NO_MODEL)), (1, 29))

    def test_the_cases_using_a_model_pick_ai_except_where_accepted(self):
        misses = {name for index, (name, files) in enumerate(MODEL.items(), 100) if not self.picked(index, files)}
        self.assertEqual(misses, MISSES)
        self.assertEqual((len(misses), len(MODEL)), (5, 38))


if __name__ == "__main__":
    unittest.main()
