/** Single-user HTTP Basic gate. No cookie/session store or public login endpoint. */
export async function authorized(request: Request, password: string): Promise<boolean> {
  const header = request.headers.get('Authorization');
  if (!header || header.length > 1024 || !/^Basic /i.test(header)) return false;
  let supplied: string;
  try { supplied = atob(header.slice(6)); } catch { return false; }
  const encoder = new TextEncoder();
  const [actual, expected] = await Promise.all([
    crypto.subtle.digest('SHA-256', encoder.encode(supplied)),
    crypto.subtle.digest('SHA-256', encoder.encode('research:' + password))
  ]);
  return crypto.subtle.timingSafeEqual(actual, expected);
}
