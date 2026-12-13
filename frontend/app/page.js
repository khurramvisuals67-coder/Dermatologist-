import Link from "next/link";
import WhatsAppButton from "../components/WhatsAppButton";
export default function Home() {
  return (
    <main className="home">
      <div className="home-card">
        <div className="brand-mark">CF</div>
        <h1>ClinicFlow AI</h1>
        <p className="muted">Dr. Sidra Arif, Aesthetic Physician, Jhelum · local prototype</p>
        <div className="home-links">
          <Link className="btn primary lg" href="/chat">Patient chat</Link>
          <Link className="btn lg" href="/dashboard">Doctor dashboard</Link>
          <WhatsAppButton className="btn wa lg" />
        </div>
        <p className="tiny muted"><Link href="/privacy">Privacy policy</Link></p>
        <p className="tiny muted">Test build: not deployed, no WhatsApp. Data marked TEST / needs review must be confirmed by the clinic.</p>
      </div>
    </main>
  );
}
