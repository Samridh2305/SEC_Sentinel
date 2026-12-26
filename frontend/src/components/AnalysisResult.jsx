import { useRef } from "react";
import ReactMarkdown from "react-markdown";

const SOURCE_LINK = "#source-";

// Turns each [2] into a Markdown link, so it can be clicked.
function linkCitations(text) {
    return text.replace(/\[(\d+)\]/g, `[$1](${SOURCE_LINK}$1)`);
}

function VerificationNote({ verification }) {

    if (!verification) {
        return null;
    }

    if (verification.status === "unchecked") {
        return (
            <p className="verification verification-warning">
                This answer could not be checked against the filings.
                Please verify it with the sources below.
            </p>
        );
    }

    const corrections = verification.corrections;

    if (corrections.length === 0) {
        return (
            <p className="verification">
                Checked against the filing text by a second AI model.
            </p>
        );
    }

    return (
        <details className="verification">
            <summary>
                Checked against the filing text by a second AI model,
                {" "}{corrections.length}
                {corrections.length === 1
                    ? " correction made"
                    : " corrections made"}
            </summary>

            <ul>
                {corrections.map((correction, index) => (
                    <li key={index}>{correction.reason}</li>
                ))}
            </ul>
        </details>
    );
}

function RiskDiffSummary({ stats }) {

    if (!stats) {
        return null;
    }

    const counts = [
        ["added", stats.added],
        ["removed", stats.removed],
        ["reworded", stats.modified],
        ["unchanged", stats.unchanged]
    ];

    return (
        <div className="risk-diff-summary">
            <p>
                Risk Factors compared in full, paragraph by paragraph:
                {" "}filed {stats.previous_filing_date} vs.
                {" "}{stats.current_filing_date}
            </p>

            <ul>
                {counts.map(([label, count]) => (
                    <li key={label} className={`risk-count risk-${label}`}>
                        <strong>{count}</strong> {label}
                    </li>
                ))}
            </ul>
        </div>
    );
}

function AnalysisResult({ result }) {

    const sourcesRef = useRef(null);

    if (!result) {
        return null;
    }

    const analysis =
        result.comparison ||
        result.answer ||
        "No analysis available.";

    const citations = result.citations ?? [];

    function openSource(event, number) {
        event.preventDefault();

        const source = sourcesRef.current?.querySelector(
            `[data-source="${number}"]`
        );

        if (source) {
            source.open = true;
            source.scrollIntoView({ behavior: "smooth", block: "nearest" });
            source.querySelector("summary").focus({ preventScroll: true });
        }
    }

    const markdownComponents = {
        a({ href, children }) {
            if (!href?.startsWith(SOURCE_LINK)) {
                return <a href={href}>{children}</a>;
            }

            const number = href.slice(SOURCE_LINK.length);

            return (
                <a
                    className="citation-marker"
                    href={href}
                    aria-label={`Show source ${number}`}
                    onClick={(event) => openSource(event, number)}
                >
                    {children}
                </a>
            );
        }
    };

    return (
        <section className="results-section">

            <div className="results-header">

                <div>
                    <h2>Analysis Results</h2>

                    <p>
                        SEC Sentinel analysis based on the selected filings.
                    </p>
                </div>

            </div>

            <div className="summary-card">

                <div>
                    <h3>Analysis</h3>

                    <RiskDiffSummary stats={result.risk_diff} />

                    <div className="analysis-content">

                        <ReactMarkdown components={markdownComponents}>
                            {citations.length > 0
                                ? linkCitations(analysis)
                                : analysis}
                        </ReactMarkdown>

                    </div>

                    {result.calculated && (
                        <p className="verification">
                            Arithmetic done by code, using figures copied
                            from the filing text.
                        </p>
                    )}

                    <VerificationNote verification={result.verification} />

                </div>

            </div>

            {citations.length > 0 && (

                <div className="sources" ref={sourcesRef}>

                    <h3>Sources</h3>

                    {citations.map((citation) => (

                        <details
                            key={citation.number}
                            className="source"
                            data-source={citation.number}
                        >
                            <summary>
                                <span className="source-number">
                                    {citation.number}
                                </span>

                                <span>
                                    {citation.ticker} {citation.form_type}
                                    {" · filed "}{citation.filing_date}
                                    {" · "}{citation.section}
                                </span>
                            </summary>

                            <p>{citation.text}</p>
                        </details>

                    ))}

                </div>

            )}

        </section>
    );
}

export default AnalysisResult;
