/** Lo que le falta a quien firma para que «Firmar» se active, en el orden en que aparece en la página. */
export type MissingStep = "code" | "signature" | "consent";

export function missingToSign({
  code,
  hasSignature,
  consent,
}: {
  code: string;
  hasSignature: boolean;
  consent: boolean;
}): MissingStep[] {
  const missing: MissingStep[] = [];
  if (!/^\d{6}$/.test(code)) missing.push("code");
  if (!hasSignature) missing.push("signature");
  if (!consent) missing.push("consent");
  return missing;
}
