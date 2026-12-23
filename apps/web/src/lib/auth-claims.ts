// Lo que la API lee del JWT de Better Auth, además de `sub`, `iss`, `aud` y `exp` (apps/api/app/auth.py).

interface Entry {
  user: { email: string; emailVerified: boolean; role?: string | null };
  session: { createdAt: Date | string };
}

export function jwtClaims({ user, session }: Entry) {
  return {
    email: user.email,
    email_verified: user.emailVerified,
    role: user.role ?? "user",
    // Cuándo se entró, no cuándo se firmó este JWT: la API solo borra la cuenta si hace menos de 24 h (`auth_time`, el
    // nombre de OpenID Connect, en segundos). Better Auth alarga la sesión sin tocar `createdAt`.
    auth_time: Math.floor(new Date(session.createdAt).getTime() / 1000),
  };
}
