// Private preview: eligibility comes only from the verified Google session,
// never a client parameter or a broadly granted database feature flag.
export const ACOUSTIC_FIELD_FLAG = "acoustic-field";
export function canUseAcousticField(user: { email: string } | null): boolean {
  return user?.email.trim().toLowerCase() === "brian@brianhurlow.com";
}
export function acousticFieldFlags(user: { email: string; flags: string[] } | null): string[] {
  const flags = (user?.flags ?? []).filter((flag) => flag !== ACOUSTIC_FIELD_FLAG);
  if (canUseAcousticField(user)) flags.push(ACOUSTIC_FIELD_FLAG);
  return flags.sort();
}
