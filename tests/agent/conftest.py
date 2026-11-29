"""Fixtures for the agent tests: config, fake Db with demo rows, TF-IDF retriever, tools, agent."""

import pytest

from agent_fakes import FakeDb, demo_tables
from examiner.agent import load_agent_config
from examiner.agent.orchestrator import Examiner
from examiner.agent.tools import ExaminerTools
from examiner.config import load_config
from examiner.rag import LOCAL_POLICIES_PATH, load_rag_config
from examiner.rag.chunker import load_policy_chunks
from examiner.rag.retriever import FallbackRetriever, TfidfRetriever


@pytest.fixture(scope="session")
def cfg():
    return load_config()


@pytest.fixture(scope="session")
def agent_cfg():
    return load_agent_config()


@pytest.fixture(scope="session")
def rag():
    r = load_rag_config(catalog="examiner_compliance")
    r["backend"] = "tfidf"  # local tests never call Vector Search
    return r


@pytest.fixture(scope="session")
def retriever(rag):
    chunks = load_policy_chunks(LOCAL_POLICIES_PATH)
    return FallbackRetriever(None, TfidfRetriever(chunks, ngram_max=rag["tfidf"]["ngram_max"]))


@pytest.fixture()
def db():
    return FakeDb(demo_tables())


@pytest.fixture()
def tools(db, cfg, agent_cfg, rag, retriever):
    return ExaminerTools(db, cfg, agent_cfg, rag, retriever)


@pytest.fixture()
def examiner(tools, cfg, agent_cfg, rag):
    return Examiner(tools, cfg, agent_cfg, rag, llm=None)
