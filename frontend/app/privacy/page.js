import Link from "next/link";

export const metadata = {
  title: "Privacy Policy - Dr. Sidra Arif",
  description: "How Dr. Sidra Arif's clinic collects, uses and protects information shared through WhatsApp, the website chat and appointment booking.",
};

const UPDATED = "12 December 2026";

export default function Privacy() {
  return (
    <main className="home" style={{ alignItems: "flex-start" }}>
      <article className="home-card" style={{ maxWidth: 760, textAlign: "left", margin: "24px auto" }}>
        <h1>Privacy Policy</h1>
        <p className="muted">Dr. Sidra Arif, Aesthetic Physician, Jhelum · Last updated {UPDATED}</p>

        <p>This policy explains what information the clinic collects when you message us on WhatsApp, use the chat on this website, or book an appointment, and how we use and protect it.</p>

        <h2>Information we collect</h2>
        <ul>
          <li><b>Contact details:</b> your name and phone number (your WhatsApp number is received automatically when you message us).</li>
          <li><b>Your messages:</b> the questions you type, including any skin, hair or treatment concerns you describe.</li>
          <li><b>Appointment details:</b> the treatment, date and time you choose, and any notes you give us.</li>
          <li><b>Patient records:</b> for existing patients, the clinic keeps visit and treatment notes as part of normal medical record keeping.</li>
        </ul>
        <p>We do not ask for payment card details, passwords or national ID numbers in the chat. Please do not send them.</p>

        <h2>How we use it</h2>
        <ul>
          <li>To answer your questions about treatments, prices and the clinic.</li>
          <li>To book, confirm, change or cancel your appointment and to send you messages about it.</li>
          <li>To let the clinic team read and reply to your conversation.</li>
          <li>To keep the service safe and working, for example to prevent spam and fix errors.</li>
        </ul>
        <p>We do not sell your information and we do not use it for advertising.</p>

        <h2>Automated replies and who sees your messages</h2>
        <p>Some replies are written by an automated assistant. To understand an unclear message, the text of your message may be sent to an AI language model provider (Groq). The assistant only answers from the clinic&apos;s approved information; it does not give medical diagnoses, and the clinic team can take over any conversation at any time. Your messages can be read by clinic staff.</p>

        <h2>Service providers</h2>
        <p>We use trusted providers to run this service. They process information only on our behalf:</p>
        <ul>
          <li><b>WhatsApp:</b> carries the messages you send us on WhatsApp. We connect our clinic number through a messaging gateway that we host ourselves (on Railway). Your use of WhatsApp is also covered by WhatsApp&apos;s own privacy policy.</li>
          <li><b>Supabase:</b> stores our database (hosted in India).</li>
          <li><b>Railway and Vercel:</b> host the application, the WhatsApp gateway and the website.</li>
          <li><b>Groq:</b> processes message text for the automated assistant, as described above.</li>
        </ul>
        <p>We may also disclose information if the law requires it.</p>

        <h2>How long we keep it</h2>
        <p>We keep chat and appointment information for as long as needed to look after you and run the clinic, and for the period required for medical records. After that it is deleted or made anonymous.</p>

        <h2>Security</h2>
        <p>Information is stored in a protected database, transmitted over encrypted connections, and the staff dashboard requires a login. No online service is completely secure, so please share only what you are comfortable sharing in a chat.</p>

        <h2>Your choices</h2>
        <p>You can ask us to see, correct or delete the information we hold about you, or stop receiving messages, by contacting the clinic using the details below. You can also stop the conversation at any time by not replying. Some medical records may need to be kept by law.</p>

        <h2>Children</h2>
        <p>This service is for adults. If you are under 18, please have a parent or guardian contact the clinic for you.</p>

        <h2>Changes to this policy</h2>
        <p>We may update this policy from time to time. The date at the top shows when it was last changed.</p>

        <h2>Contact us</h2>
        <p>
          Dr. Sidra Arif, Aesthetic Physician<br />
          Afzal Hospital, Machine Mohalla No. 3, Jhelum<br />
          Phone / WhatsApp: 0300 1797919
        </p>

        <p><Link className="btn" href="/">Back to home</Link></p>
      </article>
    </main>
  );
}
