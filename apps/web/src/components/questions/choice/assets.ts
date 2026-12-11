/** Resolve a public relative image key beneath the same-origin asset directory. */
export function assetUrl(key: string | null) {
  if (!key || key.includes("\\")) return null;
  const segments = key.split("/");
  if (segments.some((segment) => !segment || segment === "." || segment === "..")) return null;
  return "/assets/" + segments.map(encodeURIComponent).join("/");
}
