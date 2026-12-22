/** A random id. Not crypto.randomUUID, which pages opened over plain HTTP from another address don't have. */
export function randomId(): string {
  return Array.from(crypto.getRandomValues(new Uint8Array(16)), (byte) =>
    byte.toString(16).padStart(2, "0")
  ).join("")
}
