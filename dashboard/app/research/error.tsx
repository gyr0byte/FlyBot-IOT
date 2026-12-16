"use client";

export default function ResearchError({ reset }: { reset: () => void }) {
  return (
    <main className="page">
      <h1>Research unavailable</h1>
      <p role="alert">The experiment response could not be displayed.</p>
      <button onClick={reset}>Retry</button>
    </main>
  );
}
