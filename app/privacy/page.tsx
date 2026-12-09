import type { Metadata } from "next";
import Link from "next/link";
import { LegalPage } from "@/components/legal";
import { LEGAL } from "@/lib/legal";

export const metadata: Metadata = {title:"Privacy Policy — Craftors.ai"};

const sections = [
  {id:"scope", heading:"Who we are and what this covers", body:<>
    <p>This policy explains how {LEGAL.entity} (&ldquo;Craftors&rdquo;, &ldquo;we&rdquo;) collects and uses personal information when you use
      Craftors.ai (the &ldquo;Service&rdquo;). We are the controller of this information. Questions go
      to <a href={`mailto:${LEGAL.email}`}>{LEGAL.email}</a>. Our <Link href="/terms">Terms of Service</Link> also apply.</p></>},
  {id:"collect", heading:"Information we collect", body:<>
    <h3>You give us</h3>
    <ul>
      <li><strong>Account details:</strong> email address and password, stored only as a salted hash. If you use Google sign-in,
        your Google account ID and email. Optionally, a mobile number for verification codes and shipment updates.</li>
      <li><strong>Your Content:</strong> prompts, chat messages, uploaded files (such as CAD, mesh and images), requirements and
        the designs, drawings and documents generated for you.</li>
      <li><strong>Manufacturing inputs:</strong> names and addresses of the parties you enter for quote packages, NDAs and orders,
        and the names of people who signed or tested a release. Only enter details you are allowed to share.</li>
      <li><strong>Shipping details:</strong> name, address and phone number for prototype shipments.</li>
      <li><strong>Support messages</strong> you send us.</li>
    </ul>
    <h3>Created when you use the Service</h3>
    <ul>
      <li><strong>Usage records:</strong> AI tokens used per build, with project and time, to apply plan limits.</li>
      <li><strong>Session data:</strong> a random session identifier in a cookie, stored on our side only as a hash, with its expiry.</li>
      <li><strong>Technical data:</strong> IP address, used in memory to rate-limit requests and kept in standard server and
        security logs; browser type and request details in those logs.</li>
    </ul>
    <h3>From partners</h3>
    <ul>
      <li><strong>Stripe:</strong> your customer and subscription IDs, plan status and renewal date. Card details go directly to
        Stripe and are never stored by us.</li>
      <li><strong>Google:</strong> if you choose Google sign-in, your verified email and account ID.</li>
    </ul></>},
  {id:"use", heading:"How we use it", body:<>
    <ul>
      <li>Provide the Service: generate and compile designs, run engineering checks, store revisions and prepare exports and
        documents. <em>(Performance of our contract with you.)</em></li>
      <li>Accounts, sign-in, verification codes and password resets. <em>(Contract.)</em></li>
      <li>Billing, plan limits and prototype fulfilment. <em>(Contract; legal obligations for tax and accounting records.)</em></li>
      <li>Security: rate limiting, preventing abuse, and refusing requests that break our acceptable use rules.
        <em> (Legitimate interests in keeping the Service safe.)</em></li>
      <li>Service messages such as verification, receipts, shipment updates and important changes. We do not send marketing
        email or SMS without your consent. <em>(Contract; consent for marketing.)</em></li>
      <li>Fixing problems and improving reliability using aggregated usage and error information. <em>(Legitimate interests.)</em></li>
      <li>Meeting legal obligations and enforcing our Terms.</li>
    </ul>
    <p>We do not sell your personal information, share it for cross-context behavioral advertising, or use advertising or
      analytics trackers. We do not use your private projects to train AI models.</p></>},
  {id:"ai", heading:"AI processing", body:<>
    <p>To build a design, we send your prompt, the relevant project context (such as the current design, requirements and
      measurements from uploads) and, for search, short design descriptions to our AI model provider, currently OpenAI.
      OpenAI processes this as our service provider under its API terms, which state that API data is not used to train its
      models by default and may be retained for a limited period for abuse monitoring. Do not put sensitive personal information
      in prompts or uploads.</p>
    <p>Library search covers only your own projects and public reference designs. Your projects are never shown to other users.</p></>},
  {id:"share", heading:"Who we share it with", body:<>
    <p>We share personal information only with service providers that process it for us under contract, and only as needed:</p>
    <ul>
      <li><strong>OpenAI</strong> for AI generation and embeddings;</li>
      <li><strong>Stripe</strong> for payments, invoices and the billing portal;</li>
      <li><strong>Google</strong> if you choose Google sign-in;</li>
      <li><strong>Resend</strong> for account email, and <strong>Telnyx</strong> for SMS codes and shipment updates;</li>
      <li>our <strong>hosting and backup providers</strong>, which store the Service&rsquo;s database and files;</li>
      <li><strong>fabrication and shipping partners</strong>, for a prototype you request: the design files, your name, address and phone.</li>
    </ul>
    <p>Files you download and send to manufacturers yourself are shared by you, not us. We may also disclose information when required
      by law or valid legal process, to protect the safety or rights of people or the Service, or to a successor in a merger or
      acquisition, which must keep honoring this policy.</p></>},
  {id:"cookies", heading:"Cookies", body:<>
    <p>We use only strictly necessary cookies, so there is no cookie banner:</p>
    <ul>
      <li><code>craftors_session</code> keeps you signed in or keeps your guest workspace. It lasts 30 days.</li>
      <li><code>craftors_oauth_state</code> protects Google sign-in against forgery. It lasts 10 minutes.</li>
    </ul>
    <p>Stripe may set its own cookies on its checkout and billing pages, under Stripe&rsquo;s privacy policy.</p></>},
  {id:"retention", heading:"How long we keep it", body:<>
    <ul>
      <li><strong>Account and projects:</strong> until you delete them. Deleting a project removes its revisions, uploads,
        generated files and documents. Deleting your account removes the account and everything it owns.</li>
      <li><strong>Guest workspaces:</strong> until you delete them or they become unreachable when the session cookie expires; we may
        delete unreachable guest data after 90 days.</li>
      <li><strong>Verification and reset codes:</strong> expire within 10 minutes to 24 hours.</li>
      <li><strong>Billing records:</strong> kept by Stripe and us as long as tax and accounting law requires, typically up to 7 years.</li>
      <li><strong>Server logs and backups:</strong> rotated out within 30 days, after which deleted data is gone from backups too.</li>
    </ul></>},
  {id:"security", heading:"Security", body:<>
    <p>We use HTTPS, store passwords and one-time codes only as hashes, keep session cookies HTTP-only, check project access on
      every request for private files, and keep provider credentials on the server. No system is perfectly secure. If a breach
      affects your personal information, we will notify you and the authorities as the law requires.</p></>},
  {id:"rights", heading:"Your choices and rights", body:<>
    <ul>
      <li><strong>Access and export:</strong> download any design as STEP, STL, 3MF, drawings and documents from the workspace. For
        a copy of all your personal information, email us.</li>
      <li><strong>Correction:</strong> update your details in Settings or ask us.</li>
      <li><strong>Deletion:</strong> delete projects from the workspace, or your whole account in Settings → Delete account.
        Cancel any paid subscription first.</li>
      <li><strong>Objection and restriction:</strong> ask us to stop processing based on legitimate interests.</li>
      <li><strong>Withdraw consent</strong> where we rely on it, without affecting earlier processing.</li>
    </ul>
    <p>Depending on where you live, including the EEA, UK and California and other US states, you may have these rights by law, and
      the right to complain to your data protection authority. We will not discriminate against you for using them. To make a
      request, email {LEGAL.email} from your account email. We may need to verify your identity and will reply within the time the law requires,
      usually 30 days. You can use an authorized agent where the law allows.</p></>},
  {id:"transfers", heading:"International transfers", body:<>
    <p>We and our providers process information in the United States and other countries. Where the law requires, transfers out
      of the EEA, UK or Switzerland use safeguards such as the European Commission&rsquo;s Standard Contractual Clauses.</p></>},
  {id:"children", heading:"Children", body:<>
    <p>The Service is not directed to children under 13 (under 16 in the EEA and UK), and we do not knowingly collect their
      information. If you believe a child has given us information, contact us and we will delete it.</p></>},
  {id:"changes", heading:"Changes to this policy", body:<>
    <p>We will post updates here and change the date above. For material changes, we will tell account holders by email or in the
      Service before they take effect.</p></>},
  {id:"contact", heading:"Contact", body:<>
    <p>{LEGAL.entity}<br/>{LEGAL.address}<br/><a href={`mailto:${LEGAL.email}`}>{LEGAL.email}</a></p></>},
];

export default function Privacy() {
  return <LegalPage title="Privacy Policy" sections={sections}
    summary="The short version: we collect what we need to run your account and build your designs, send prompts to our AI provider to generate them, never sell your data or use ad trackers, keep your projects private, and let you delete everything from Settings."/>;
}
