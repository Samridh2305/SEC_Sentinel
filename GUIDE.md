# SEC Sentinel: the easy guide

This explains what the project does today, starting from the version you built.
You don't need to read any code to follow it. File links are there for when you want to look.

**Short on time?** Read parts 1, 2 and 3.

---

## 1. The idea in one minute

A company's SEC filing can be 100 pages long. SEC Sentinel lets you ask a question about it and get an answer **with proof from the filing**.

It works like an open-book exam:

1. Cut the book (the filing) into small pieces.
2. Find the pieces that match the question.
3. Give only those pieces to an AI and ask it to answer from them.

This is called **RAG** (retrieval-augmented generation). You had already built it. Almost everything I added makes one of those steps more reliable, or checks the result.

---

## 2. Before and now

| Step | What you built | What it does now |
|---|---|---|
| Read the filing | Took the text out of the HTML | Also keeps paragraphs and table rows together |
| Cut into chunks | Split by section, then by size | Same idea, but cuts at paragraph ends |
| Search | By meaning only | By meaning **and** exact words, then re-ranked |
| Choose an agent | Router with 2 choices | Supervisor with 4 agents, and it can use several |
| Write the answer | OpenAI | Claude, with a source number after each fact |
| Check the answer | Nothing | A second AI model checks it against the filing |
| Do maths | The AI did it | Code does it |
| Know if it's good | Try it by hand | 56 test questions with known answers |

Your main structure is still there: FastAPI, Postgres with pgvector, LangGraph and React.

---

## 3. What happens when you ask a question

Example: *"What was Apple's net margin, and what new risks did it add?"*

```text
Your question
     |
SUPERVISOR        "Two parts: one needs maths, one needs a risk comparison"
     |
     +--> QUANT agent       --> CHECKER --+
     |                                    |
     +--> RISK-DIFF agent   --> CHECKER --+
                                          |
                                      COMBINE    puts both parts together
                                          |
                                  Answer + sources
```

The parts run one after the other. Most questions have only one part, so they use one agent.

### The four agents

| Agent | Used for | Example |
|---|---|---|
| **Answer** | Finding a fact in one filing | "How many employees does Apple have?" |
| **Comparison** | What changed between two filings | "How did headcount change since last quarter?" |
| **Risk-diff** | What changed in the Risk Factors section | "What new risks did Apple add?" |
| **Quant** | Anything that needs maths | "What was the net profit margin?" |

You built the first two. Risk-diff and Quant are new.

---

## 4. Each change, and why

### Cleaner chunks
**Problem:** every bit of text went on its own line. A table row like `Net income | $132,175 | $112,010` was broken into separate pieces, so the numbers lost their meaning.
**Fix:** each table row stays on one line, paragraphs stay whole, and page numbers and hidden data are removed.
**Files:** [filing_parser.py](extraction/filing_parser.py), [section_extractor.py](extraction/section_extractor.py), [chunker.py](ingestion/chunker.py)

### Better search
**Problem:** searching by meaning is weak at exact terms, such as a "Net income" row in a table.
**Fix:** two searches run together and their results are merged:
- **Meaning search** finds text about the same idea.
- **Keyword search** finds the exact words.

Then a **reranker** reads the best 30 chunks more carefully and moves the most useful ones up. It is a free Hugging Face model that runs on your Mac.
**Files:** [vector_retriever.py](retrieval/vector_retriever.py), [reranker.py](retrieval/reranker.py)

### Claude instead of OpenAI
All Claude calls go through one file, using LangChain. To change the main model, you change one line there.
**File:** [llm.py](generation/llm.py)

### Citations
The passages are numbered before Claude sees them, and Claude puts the number after each fact, like `[1]`. Code removes any number that doesn't match a real passage. In the app, clicking a number opens the passage.
**File:** [citations.py](generation/citations.py)

### Citation checker
**Problem:** an answer can have the right number and still include a false sentence.
**Fix:** a second, stronger model reads each line next to the filing text, and corrects or removes wrong lines before you see them.
**File:** [citation_checker.py](agents/citation_checker.py)

### Risk-diff agent
**Problem:** search only sees some of the text, so it can't safely say a risk is "new" or "removed".
**Fix:** code compares the **whole** Risk Factors section of both filings, paragraph by paragraph. Claude only explains the differences that code found.
**Files:** [section_diff.py](analysis/section_diff.py), [risk_diff_service.py](services/risk_diff_service.py)

### Quant agent
**Problem:** AI models can make mistakes in maths.
**Fix:** they share the work:
- Claude chooses the figures and the formula.
- Code checks that each figure is really in the filing, then calculates.

```text
Net margin = Net income $132,175 million ÷ Net sales $478,834 million = 27.6%
```

**Files:** [calculator.py](analysis/calculator.py), [quant_generator.py](generation/quant_generator.py), [quant_service.py](services/quant_service.py)

### Supervisor
It replaces your router. The router picked one agent. The supervisor can split a question into up to three parts and give each part to the right agent.
**Files:** [supervisor.py](agents/supervisor.py), [graph.py](agents/graph.py)

---

## 5. Two kinds of testing

These are easy to mix up.

| | Tests | Eval |
|---|---|---|
| Question it answers | "Does the code work?" | "Are the answers good?" |
| Uses real Claude? | No, fake replies | Yes |
| Cost | Free | Costs credits |
| How many | 144 tests | 56 questions |
| Where | [tests/](tests/) | [evaluation/](evaluation/) |

**The eval** asks questions whose answers we already know, then scores the app: did it pick the right agent, find the right text and give the right value? Another Claude model, the **judge**, checks whether every sentence is supported by the filing.

**The baseline** is a saved score. After a change, you compare with it to see if things got better or worse.

**GitHub Actions** runs the free tests every time you push. It never calls Claude.

---

## 6. What is proven and what isn't

**Proven with real Claude (41 questions, 22 December 2026):**
- 41 of 41 answers had the right key facts
- 271 of 272 claims were supported by the filings
- It took about 5 seconds per question

This was measured **before** risk-diff, quant and the supervisor were added.

**Not proven yet:**
- **Risk-diff:** its 6 questions passed once with real Claude, but the code changed after that.
- **Quant and supervisor:** tested only with fake Claude replies.

One full eval run would check all of this. It costs credits, roughly $4–5.

---

## 7. Which model does what

| Job | Model | Cost |
|---|---|---|
| Supervisor and all four agents | Claude Haiku 5.5 | Very low |
| Citation checker | Claude Sonnet 5.5 | Most of the cost of a question |
| Eval judge | Claude Opus 5.5 | Highest, but only during evals |
| Search and reranker | Hugging Face models on your Mac | Free |

---

## 8. Commands you'll use

Run these from the project folder.

Start the backend:

```bash
.venv/bin/python -m uvicorn main:app --reload
```

Start the frontend, in a second terminal:

```bash
npm --prefix frontend run dev
```

Run the tests (free):

```bash
.venv/bin/python -m pytest -q
```

Check only the search part of the eval (free):

```bash
.venv/bin/python -m evaluation.run_eval --retrieval-only
```

Run a few eval questions with real Claude (**uses credits**):

```bash
.venv/bin/python -m evaluation.run_eval --only quant --no-judge
```

---

## 9. If you want to read the code

Read in this order. It follows a question through the app.

1. [ask_api.py](api/ask_api.py): where the question arrives
2. [graph.py](agents/graph.py): the map of all agents
3. [supervisor.py](agents/supervisor.py): how agents are chosen and answers joined
4. [nodes.py](agents/nodes.py): one small function per agent
5. [answer_service.py](services/answer_service.py): the simplest agent, search then answer
6. [vector_retriever.py](retrieval/vector_retriever.py): the search
7. [citation_checker.py](agents/citation_checker.py): the final check

**What each folder is for:**

| Folder | Job |
|---|---|
| `api/` | Receives requests |
| `agents/` | Decides who does what |
| `services/` | The steps for each kind of question |
| `retrieval/` | Search |
| `generation/` | Talks to Claude |
| `prompts/` | The instructions given to Claude |
| `analysis/` | Plain code with no AI: comparing text and maths |
| `extraction/`, `ingestion/`, `embeddings/` | Turn a filing into chunks in the database |
| `evaluation/` | Measures answer quality |

`agents/quant_agent.py` is an early draft that nothing uses now. The working quant agent is in the files listed in part 4.

---

## 10. Word list

- **Chunk:** a small piece of a filing.
- **Embedding:** a list of numbers that stands for the meaning of a text, so similar texts can be found.
- **pgvector:** the Postgres add-on that stores and searches embeddings.
- **Reranker:** a model that re-orders search results more carefully.
- **Agent:** here, a step that handles one kind of question.
- **LangGraph:** the library that connects the agents.
- **LangChain:** the library used to call Claude.
- **Prompt:** the instructions sent to the AI.
- **Token:** a piece of a word. AI usage is billed per token.
- **Hallucination:** when an AI states something that isn't true or isn't in the source.
- **Faithfulness:** how much of an answer is supported by the source.
- **Regression:** something that used to work and now doesn't.

---

## 11. The whole project in five sentences

> SEC Sentinel answers questions about SEC filings using only the text of those filings.
> A supervisor sends each question, or each part of it, to one of four agents.
> Anything that must be exact, such as comparing text or doing maths, is done by code instead of AI.
> A second model checks every answer against the filing, and each fact links to its source.
> An eval with known answers shows whether a change made the app better or worse.
