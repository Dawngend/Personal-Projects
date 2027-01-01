export function promptOwnerKeyForDelete(title: string): string | null {
  const key = window.prompt(`Enter the owner key to delete "${title}". This cannot be undone.`);
  if (!key) return null;
  return key;
}
