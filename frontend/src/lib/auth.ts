/**
 * Auth readiness. The backend runs with AUTH_MODE=none until you turn login on.
 * When you add Supabase or Clerk, register a token provider once at startup, e.g.
 *
 *   // Supabase
 *   setTokenProvider(async () => (await supabase.auth.getSession()).data.session?.access_token ?? null);
 *   // Clerk (React): inside a component
 *   const { getToken } = useAuth(); useEffect(() => setTokenProvider(() => getToken()), [getToken]);
 *
 * REST calls then send `Authorization: Bearer <token>`, and the WebSocket sends
 * {"action":"auth","token"} as its first message and refreshes it every 45 s
 * (Clerk session tokens live ~60 s; Supabase tokens ~1 h).
 */
type Provider = () => Promise<string | null>;
let provider: Provider | null = null;

export function setTokenProvider(p: Provider | null): void {
  provider = p;
}

export async function getToken(): Promise<string | null> {
  if (!provider) return null;
  try {
    return await provider();
  } catch {
    return null;
  }
}

export const authEnabled = () => provider !== null;
