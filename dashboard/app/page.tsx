import Link from "next/link";
import Dashboard from "./Live";

export const dynamic = "force-dynamic";

export default function Home() {
  if (process.env.FLYBOT_RESEARCH_ONLY !== "1") return <Dashboard />;
  return <main className="page">
    <header className="top"><h1>FlyBot · Read only</h1>
      <nav><Link href="/research">Research</Link><Link href="/history">History</Link>
        <form method="post" action="/api/logout"><button className="link">Sign out</button></form></nav>
    </header>
    <p>Live telemetry and robot commands are disabled for this local research session.</p>
  </main>;
}
