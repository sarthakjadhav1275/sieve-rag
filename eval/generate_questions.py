import json
from pathlib import Path

UNIQUE_TOPICS: list[tuple[str, str, str]] = [
    # (question, difficulty, rewording_or_empty)
    ("What is Word Sense Disambiguation?", "easy", "Define Word Sense Disambiguation."),
    ("What is Lesk's Algorithm?", "easy", "Explain what Lesk's algorithm does."),
    ("What is a gloss in Lesk's Algorithm?", "easy", "Define gloss in the context of Lesk's algorithm."),
    ("How does Lesk's Algorithm select the correct word sense?", "medium", "How does Lesk's algorithm pick the right meaning of a word?"),
    ("Explain the bank example used in Lesk's Algorithm.", "medium", "Describe the river bank vs financial bank example in Lesk's algorithm."),
    ("List the advantages of Lesk's Algorithm.", "easy", "What are the benefits of using Lesk's algorithm?"),
    ("List the limitations of Lesk's Algorithm.", "easy", "What are the drawbacks of Lesk's algorithm?"),
    ("Name four applications of Word Sense Disambiguation.", "easy", "Where is Word Sense Disambiguation applied?"),
    ("Why does Lesk's Algorithm struggle with short sentences?", "hard", ""),
    ("Why does exact-word matching limit Lesk's Algorithm?", "hard", ""),
    ("Compare Lesk's Algorithm and supervised WSD and explain why they differ.", "hard", ""),
    ("What is the supervised learning approach for WSD?", "easy", "Explain supervised WSD."),
    ("What training data is required for supervised WSD?", "easy", "What kind of dataset does supervised WSD need?"),
    ("What features are used in supervised WSD?", "medium", ""),
    ("How does a classifier predict word sense in supervised WSD?", "medium", ""),
    ("What is anaphoric reference?", "easy", "Define anaphoric reference."),
    ("Give an example of anaphoric reference.", "easy", "Provide an example showing anaphoric reference."),
    ("What is cataphoric reference?", "easy", "Define cataphoric reference."),
    ("Give an example of cataphoric reference.", "easy", "Provide an example showing cataphoric reference."),
    ("What is exophoric reference?", "easy", "Define exophoric reference."),
    ("Give an example of exophoric reference.", "easy", "Provide an example showing exophoric reference."),
    ("Why is anaphoric reference resolution difficult when multiple candidates exist?", "hard", ""),
    ("Why must a cataphoric resolver look ahead in the text?", "hard", ""),
    ("Why does exophoric reference require situational context?", "hard", ""),
    ("Compare anaphoric, cataphoric, and exophoric references.", "hard", ""),
    ("What is discourse analysis?", "easy", "Define discourse analysis."),
    ("What is pragmatic analysis?", "easy", "Define pragmatic analysis."),
    ("How do pragmatic and discourse analysis help NLP systems?", "medium", "Why are pragmatic and discourse analysis important in NLP?"),
    ("Compare pragmatic analysis and discourse analysis.", "hard", ""),
    ("What is Hobbs' Algorithm?", "easy", "Define Hobbs' algorithm."),
    ("How does Hobbs' Algorithm traverse a parse tree?", "medium", "Explain how Hobbs' algorithm searches a syntax tree."),
    ("In what order does Hobbs' Algorithm search branches?", "easy", ""),
    ("What kind of input structure does Hobbs' Algorithm require?", "easy", ""),
    ("What are the main steps of Hobbs' Algorithm?", "medium", "List the steps followed by Hobbs' algorithm."),
    ("What is Centering Theory?", "easy", "Define Centering Theory."),
    ("What is the goal of Centering Theory in discourse?", "medium", ""),
    ("Compare and contrast Hobbs' Algorithm and Centering Theory.", "hard", ""),
    ("Why is Hobbs' Algorithm considered syntax-based?", "hard", ""),
    ("Why is Centering Theory focused on local coherence?", "hard", ""),
    ("What is text summarization?", "easy", "Define text summarization."),
    ("What is extractive summarization?", "easy", "Define extractive text summarization."),
    ("What is abstractive summarization?", "easy", "Define abstractive text summarization."),
    ("Compare extractive and abstractive summarization.", "hard", ""),
    ("Give two applications of text summarization.", "easy", ""),
    ("What is Machine Translation?", "easy", "Define Machine Translation."),
    ("Give an example of Machine Translation.", "easy", ""),
    ("What are common challenges in Machine Translation?", "medium", ""),
    ("How does WSD improve Machine Translation?", "hard", ""),
    ("What is Information Retrieval?", "easy", "Define Information Retrieval."),
    ("What is Information Extraction?", "easy", "Define Information Extraction."),
    ("Compare Information Retrieval and Information Extraction in detail.", "hard", ""),
    ("Give an example of an organization entity in Information Extraction.", "easy", ""),
    ("What is Named Entity Recognition in Information Extraction?", "medium", "Define Named Entity Recognition."),
    ("How does Information Retrieval differ from Information Extraction in output format?", "hard", ""),
    ("Why do search engines rely on Information Retrieval?", "hard", ""),
    ("What role does WordNet play in Lesk's Algorithm?", "medium", "How is WordNet used in Lesk's algorithm?"),
    ("Does Lesk's Algorithm require a manually labeled corpus?", "easy", "Does Lesk's algorithm need labeled training data?"),
    ("What is overlap score in Lesk's Algorithm?", "easy", "Define overlap score in Lesk's algorithm."),
    ("How can WSD improve information retrieval results?", "hard", ""),
    ("How do chatbots and virtual assistants benefit from WSD?", "medium", ""),
    ("What is reference resolution in NLP?", "easy", "Define reference resolution."),
    ("Why is reference resolution important for discourse coherence?", "hard", ""),
    ("What is an antecedent in reference resolution?", "easy", "Define antecedent."),
    ("In the sentence John bought a book and he read it, what does he refer to?", "easy", ""),
    ("In When she arrived Priya started the meeting, what type of reference is she?", "medium", ""),
    ("What makes Please give me that an exophoric reference?", "medium", ""),
    ("What is local coherence in Centering Theory?", "medium", ""),
    ("What is a forward-looking center in Centering Theory?", "medium", ""),
    ("What is a backward-looking center in Centering Theory?", "medium", ""),
    ("How does Hobbs' Algorithm handle pronouns like He?", "medium", ""),
    ("What are the pros and cons of rule-based Hobbs' Algorithm?", "hard", ""),
    ("What are the pros and cons of supervised WSD?", "hard", ""),
    ("What are the pros and cons of extractive summarization?", "hard", ""),
    ("What are the pros and cons of abstractive summarization?", "hard", ""),
    ("Explain step by step how Lesk's Algorithm disambiguates bank.", "hard", ""),
    ("Explain step by step how Hobbs' Algorithm resolves a pronoun.", "hard", ""),
    ("Why is abstractive summarization harder than extractive summarization?", "hard", ""),
    ("What is the difference between a document collection and structured facts in IR vs IE?", "hard", ""),
    ("How does discourse analysis maintain context across sentences?", "medium", ""),
    ("Why can't sentence-level analysis alone solve pronoun resolution?", "hard", ""),
]

# Expand to 140 unique + 60 rewordings = 200 total
EXTRA_UNIQUE = [
    ("What is lexical ambiguity?", "easy"),
    ("What is a word sense?", "easy"),
    ("What is a dictionary gloss?", "easy"),
    ("What is context window in WSD?", "medium"),
    ("How does surrounding context help disambiguate words?", "medium"),
    ("What is a parse tree in Hobbs' Algorithm?", "easy"),
    ("What is a noun phrase candidate in Hobbs' Algorithm?", "medium"),
    ("What does breadth-first search mean in Hobbs' Algorithm?", "medium"),
    ("Why does Hobbs' Algorithm check number and gender agreement?", "hard"),
    ("What is a transition state in Centering Theory?", "medium"),
    ("What is a continue transition in Centering Theory?", "medium"),
    ("What is a retain transition in Centering Theory?", "medium"),
    ("What is a shift transition in Centering Theory?", "medium"),
    ("Why is entity salience important in Centering Theory?", "hard"),
    ("What is coreference resolution?", "easy"),
    ("How does coreference resolution relate to anaphora?", "hard"),
    ("What is pronominal anaphora?", "easy"),
    ("What is zero anaphora?", "medium"),
    ("What is pragmatic context?", "easy"),
    ("Give an example of pragmatic inference.", "medium"),
    ("Why is sarcasm a pragmatic challenge?", "hard"),
    ("What is coherence vs cohesion in discourse?", "hard"),
    ("How are discourse markers used in text?", "medium"),
    ("What is single-document summarization?", "easy"),
    ("What is multi-document summarization?", "easy"),
    ("What is query-focused summarization?", "medium"),
    ("What is ROUGE in summarization evaluation?", "medium"),
    ("What is BLEU in Machine Translation?", "medium"),
    ("What is statistical Machine Translation?", "medium"),
    ("What is neural Machine Translation?", "medium"),
    ("Compare statistical and neural Machine Translation.", "hard"),
    ("What is a named entity?", "easy"),
    ("List three common Named Entity Recognition categories.", "easy"),
    ("What is relation extraction?", "medium"),
    ("What is event extraction in IE?", "medium"),
    ("How does tokenization affect Information Extraction?", "hard"),
    ("What is precision and recall in Information Retrieval?", "medium"),
    ("What is TF-IDF in Information Retrieval?", "medium"),
    ("Compare keyword search in IR with template filling in IE.", "hard"),
    ("Why is Infosys tagged as an Organization in IE?", "medium"),
    ("What is polysemy?", "easy"),
    ("What is homonymy?", "easy"),
    ("Compare polysemy and homonymy.", "hard"),
    ("Why does WSD matter for question answering systems?", "hard"),
    ("What is unsupervised WSD?", "medium"),
    ("What is knowledge-based WSD?", "easy"),
    ("Compare knowledge-based WSD and supervised WSD.", "hard"),
    ("What is a sense inventory?", "easy"),
    ("Why is Senseval or SemEval used in WSD?", "medium"),
    ("What is the most frequent sense baseline in WSD?", "medium"),
    ("Why is the most frequent sense baseline hard to beat?", "hard"),
    ("What is a collocation feature in supervised WSD?", "medium"),
    ("What is a bag-of-words feature in WSD?", "medium"),
    ("Why does dictionary quality affect Lesk's Algorithm?", "hard"),
    ("What is simplified Lesk's Algorithm?", "medium"),
    ("What is extended Lesk's Algorithm?", "medium"),
    ("Compare original Lesk and extended Lesk.", "hard"),
    ("How does sentence length affect Lesk's overlap?", "hard"),
    ("Why is Lesk's Algorithm computationally expensive for many senses?", "hard"),
    ("Summarize the main topics covered in the NLP assignments.", "medium"),
]


def main() -> None:
    rows: list[dict] = []
    idx = 1

    # First add 80 unique + 60 rewordings (interleaved so cache sees canonical first)
    rewordings_added = 0
    for q, diff, rew in UNIQUE_TOPICS:
        cid = f"q{idx:03d}"
        rows.append(
            {
                "id": cid,
                "question": q,
                "difficulty": diff,
                "is_rewording": False,
                "canonical_id": cid,
            }
        )
        idx += 1
        if rew and rewordings_added < 60:
            rid = f"q{idx:03d}"
            rows.append(
                {
                    "id": rid,
                    "question": rew,
                    "difficulty": diff,
                    "is_rewording": True,
                    "canonical_id": cid,
                }
            )
            idx += 1
            rewordings_added += 1

    # Add remaining unique questions and 25 more rewordings up to 200 total
    for q, diff in EXTRA_UNIQUE:
        if len(rows) >= 200:
            break
        cid = f"q{idx:03d}"
        rows.append(
            {
                "id": cid,
                "question": q,
                "difficulty": diff,
                "is_rewording": False,
                "canonical_id": cid,
            }
        )
        idx += 1
        if rewordings_added < 60 and q.startswith("What is "):
            rew = "Explain " + q[len("What is "):].rstrip("?") + "."
            rid = f"q{idx:03d}"
            rows.append(
                {
                    "id": rid,
                    "question": rew,
                    "difficulty": diff,
                    "is_rewording": True,
                    "canonical_id": cid,
                }
            )
            idx += 1
            rewordings_added += 1

    out_path = Path("eval/questions.jsonl")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r) + "\n")

    unique_count = sum(1 for r in rows if not r["is_rewording"])
    rew_count = sum(1 for r in rows if r["is_rewording"])
    print(f"Wrote {len(rows)} questions ({unique_count} unique, {rew_count} rewordings) to {out_path}")


if __name__ == "__main__":
    main()
