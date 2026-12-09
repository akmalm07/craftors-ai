// Business details used by the Terms of Service and Privacy Policy. Set them in the web environment before launch;
// unset values render as bracketed placeholders so a missing detail is visible on the page.
export const LEGAL = {
  entity: process.env.NEXT_PUBLIC_LEGAL_ENTITY || "[Company legal name]",
  email: process.env.NEXT_PUBLIC_LEGAL_EMAIL || "[legal@your-domain]",
  address: process.env.NEXT_PUBLIC_LEGAL_ADDRESS || "[Registered business address]",
  jurisdiction: process.env.NEXT_PUBLIC_LEGAL_JURISDICTION || "[State or country of governing law]",
  updated: "December 8, 2026",
};
