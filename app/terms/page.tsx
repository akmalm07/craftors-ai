import type { Metadata } from "next";
import Link from "next/link";
import { LegalPage } from "@/components/legal";
import { LEGAL } from "@/lib/legal";

export const metadata: Metadata = {title:"Terms of Service — Craftors.ai"};

const sections = [
  {id:"agreement", heading:"Agreement", body:<>
    <p>These Terms of Service (&ldquo;Terms&rdquo;) govern your use of Craftors.ai, including the website, design workspace,
      AI builder, design library, manufacturing documents and prototype shipments (the &ldquo;Service&rdquo;), provided
      by {LEGAL.entity} (&ldquo;Craftors&rdquo;, &ldquo;we&rdquo;, &ldquo;us&rdquo;). By using the Service, including as a guest,
      you agree to these Terms and to our <Link href="/privacy">Privacy Policy</Link>. If you use the Service for an
      organization, you agree for that organization and confirm you may bind it.</p>
    <p>You must be at least 18, or the age of majority where you live, to create an account or buy a plan. Users aged
      13 to 17 may use a guest workspace only with a parent or guardian&rsquo;s permission. The Service is not for children under 13.</p></>},
  {id:"accounts", heading:"Guest workspaces and accounts", body:<>
    <p>You can start without an account. A guest workspace is tied to a cookie in your browser and includes one project and
      a one-time AI allowance. Clearing cookies or switching browsers can lose access to a guest workspace. Create an account
      to keep your work.</p>
    <p>Keep your sign-in details secure. You are responsible for activity under your account. Tell us promptly at {LEGAL.email} if
      you believe your account has been accessed without permission. Do not create several accounts or guest workspaces
      to get around plan limits.</p></>},
  {id:"plans", heading:"Plans, AI tokens and limits", body:<>
    <p>AI features use tokens. Your plan sets your allowance, the number of projects, and any included prototype shipments.
      Current plans are shown in the workspace and in Settings.</p>
    <ul>
      <li><strong>Guest:</strong> one project and a one-time allowance. When it runs low, the remaining allowance is reserved
        for getting the existing design to pass its tests.</li>
      <li><strong>Accounts:</strong> a daily allowance that resets at 00:00 UTC. When it is used up, you can finish the current
        design to a minimum working state from the reserve, wait for the reset, or upgrade.</li>
    </ul>
    <p>Unused tokens do not roll over and have no cash value. Token counts are estimates measured by our servers, and our
      records decide usage. We may change allowances, project limits or features. If a change reduces what a paid plan
      includes, we will tell you at least 30 days in advance, and you may cancel before it takes effect.</p></>},
  {id:"billing", heading:"Subscriptions and payment", body:<>
    <p>Paid plans are monthly subscriptions billed in advance through our payment processor, Stripe. Prices are shown in
      US dollars before any applicable tax. <strong>Subscriptions renew automatically each month until you cancel.</strong> You
      can cancel at any time from Settings → Plan → Manage billing; cancellation takes effect at the end of the current
      billing period, and you keep paid features until then.</p>
    <p>Except where the law requires otherwise, payments are non-refundable, including for partly used months and unused
      tokens or shipments. If we cannot provide the Service because of a fault on our side, contact us and we will make it
      right, which may include a refund. If a payment fails, we may move the account to the free plan. We will give at least 30 days&rsquo;
      notice of any price increase, which applies from your next billing period after the notice.</p></>},
  {id:"prototypes", heading:"Prototype shipments", body:<>
    <p>The Studio plan includes up to three prototype shipments per calendar month (UTC). Unused shipments do not carry over.
      Shipments are currently available to US addresses only. Only a compiled revision with no failing automated tests can be
      requested. We may decline or cancel a request that breaks these Terms, cannot be produced safely with our processes, or
      would be sent to an address we cannot deliver to. A declined request does not use up a shipment.</p>
    <p>Prototypes are engineering samples for evaluation. They are not certified, inspected for regulatory compliance, or
      intended for sale, for children, or for any safety-critical use. Delivery dates are estimates. Risk of loss passes to you on
      delivery to the carrier&rsquo;s confirmed destination. Report damaged or missing shipments within 14 days of delivery.</p></>},
  {id:"content", heading:"Your content and designs", body:<>
    <p>&ldquo;Your Content&rdquo; means the prompts, messages, files you upload, requirements, production inputs and the designs,
      CAD models, drawings, firmware and documents generated for you. As between you and us, you own Your Content, and we
      claim no ownership of designs generated for you.</p>
    <p>You give us a worldwide, non-exclusive, royalty-free license to host, copy, process, transmit and display Your Content
      only to operate, secure and improve the Service for you, including sending it to the AI and infrastructure providers
      listed in our Privacy Policy. Your projects are private to your workspace. We do not show them to other users or add them
      to the public design library without your permission.</p>
    <p>You confirm you have the rights to everything you upload and that Your Content does not infringe anyone else&rsquo;s rights.
      Because AI output is generated from patterns, similar designs may be produced for other users, and we cannot guarantee
      that generated designs are unique or free of third-party rights. You are responsible for checking patents, trademarks and
      other rights before you make or sell a product.</p></>},
  {id:"library", heading:"Design library and open-source material", body:<>
    <p>The design library includes reference designs published by third parties under open-source licenses, such as the MIT
      license. Each entry shows its source, copyright holder and license. Those licenses, not these Terms, govern your use of that
      material, and you must keep the required notices when you reuse it. Templates and example dimensions are generic and must
      be checked against your actual parts.</p></>},
  {id:"engineering", heading:"AI output and engineering checks", body:<>
    <p><strong>Designs, analyses, bills of materials, drawings, firmware and documents produced by the Service are generated by
      AI and automated tools and may be incomplete or wrong.</strong> Engineering checks such as fit, wall thickness, stress, thermal,
      power and print-time estimates are first-order screening approximations, documented beside their results. They are not a
      substitute for qualified engineering review, physical testing, or certification.</p>
    <p>Before manufacturing, selling or relying on anything made with the Service, you must have it independently checked and
      tested for its intended use. Do not use the Service as the sole basis for medical devices, vehicles, aircraft, pressure
      vessels, electrical mains equipment, lithium battery packs, children&rsquo;s products, protective equipment, or any product
      where failure could cause injury or major damage.</p></>},
  {id:"manufacturing", heading:"Manufacturing documents and suppliers", body:<>
    <p>The Service can prepare quote packages, purchase orders, work orders and non-disclosure agreement templates. NDA and
      other templates are provided for convenience, are not legal advice, and should be reviewed by your own counsel. Agreements,
      quotes and orders you make with manufacturers or suppliers are between you and them. We are not a party to them and are
      not responsible for their performance, pricing, quality or confidentiality.</p></>},
  {id:"use", heading:"Acceptable use", body:<>
    <p>You must not use the Service to:</p>
    <ul>
      <li>design or obtain firearms, firearm parts or accessories that increase lethality, ammunition, explosives or
        incendiary devices, or any weapon intended to injure people;</li>
      <li>make anything illegal where you or the product will be, or designs intended to evade law enforcement, surveillance
        laws or product safety rules;</li>
      <li>upload content you do not have rights to, malware, or personal data of others without a lawful basis;</li>
      <li>break, probe or overload the Service, get around limits or security, or access other users&rsquo; projects;</li>
      <li>scrape the Service or use it, or its output, to build a competing AI design service; or</li>
      <li>resell or share account access, except as a plan expressly allows.</li>
    </ul>
    <p>Requests that break these rules may be refused automatically. We may remove content and suspend or close accounts that
      break these Terms.</p></>},
  {id:"third-parties", heading:"Third-party services", body:<>
    <p>The Service relies on third parties, including AI model providers, Stripe for payments, Google for optional sign-in, and
      email and SMS providers. Their own terms apply to your use of their services, and we are not responsible for their
      availability or acts.</p></>},
  {id:"ours", heading:"Our intellectual property", body:<>
    <p>The Service, its software, interface, templates and the Craftors name and logos belong to us or our licensors. We grant
      you a limited, revocable, non-transferable right to use the Service under these Terms. Feedback you send us may be used
      without obligation to you.</p></>},
  {id:"termination", heading:"Suspension and termination", body:<>
    <p>You may stop using the Service at any time and delete your account from Settings. We may suspend or end your access if you
      break these Terms, if required by law, or if continuing would expose us or others to harm. Where reasonable, we will give
      notice and a chance to download your designs first. If we end the Service entirely, we will give at least 30 days&rsquo; notice and
      refund any prepaid fees for the unused period.</p>
    <p>Sections on your content license (to the extent needed to complete deletion), disclaimers, limitation of liability,
      indemnity and governing law survive termination.</p></>},
  {id:"disclaimers", heading:"Disclaimers", body:<>
    <p className="legal-caps">The Service and all output are provided &ldquo;as is&rdquo; and &ldquo;as available&rdquo;. To the fullest extent permitted by law,
      we disclaim all warranties, express or implied, including merchantability, fitness for a particular purpose, title and
      non-infringement, and any warranty that output is accurate, safe, manufacturable or fit for use, or that the Service will be
      uninterrupted or error-free.</p></>},
  {id:"liability", heading:"Limitation of liability", body:<>
    <p className="legal-caps">To the fullest extent permitted by law, we will not be liable for any indirect, incidental, special, consequential or
      punitive damages, or for lost profits, revenue, data or goodwill, or for injury or damage caused by products made from output
      of the Service. Our total liability for all claims relating to the Service is limited to the greater of the amount you paid us
      in the 12 months before the claim arose and US $50.</p>
    <p>Some places do not allow these exclusions or limits, so they apply to you only as far as the law allows. Nothing in these Terms
      limits liability that cannot be limited by law.</p></>},
  {id:"indemnity", heading:"Indemnity", body:<>
    <p>You will defend and indemnify Craftors against third-party claims, and related costs, arising from Your Content, products you
      make or sell using the Service, or your breach of these Terms or the law.</p></>},
  {id:"law", heading:"Governing law and disputes", body:<>
    <p>These Terms are governed by the laws of {LEGAL.jurisdiction}, without regard to conflict-of-laws rules. Before filing a claim,
      contact us at {LEGAL.email} so we can try to resolve it informally within 30 days. Disputes will be resolved in the courts located
      in {LEGAL.jurisdiction}, unless the law where you live gives you the right to bring proceedings there. Consumers keep any
      mandatory rights under local law.</p></>},
  {id:"changes", heading:"Changes to these Terms", body:<>
    <p>We may update these Terms. For material changes, we will notify account holders by email or in the Service at least 14 days
      before they take effect. Continuing to use the Service after that means you accept the updated Terms. If you do not agree, stop
      using the Service and cancel any subscription.</p></>},
  {id:"contact", heading:"Contact", body:<>
    <p>{LEGAL.entity}<br/>{LEGAL.address}<br/><a href={`mailto:${LEGAL.email}`}>{LEGAL.email}</a></p></>},
];

export default function Terms() {
  return <LegalPage title="Terms of Service" sections={sections}
    summary="The short version: you own your designs, AI output must be checked by you before anything is built or sold, paid plans renew monthly until you cancel, and the Service may not be used for weapons or anything illegal. The full terms below control."/>;
}
