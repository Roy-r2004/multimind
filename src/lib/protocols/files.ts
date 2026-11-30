/** Extra files an addiction can carry (read as text by the backend). */
export const ADDICTION_FILE_ACCEPT = ".txt,.md,.docx";

const ALLOWED_EXTENSIONS = [".txt", ".md", ".docx"];

export function isAllowedAddictionFile(file: File): boolean {
  const name = file.name.toLowerCase();
  return ALLOWED_EXTENSIONS.some((ext) => name.endsWith(ext));
}
