import React from 'react';

/* ─────────────────────────────────────────────────────────────
   Klypa brand logo.

   Uses the exact supplied lockup artwork — no re-typeset wordmark.
   tone="auto" swaps between the white and dark lockups with the app
   theme; use tone="light" on fixed dark brand panels.
   ───────────────────────────────────────────────────────────── */

interface LogoProps {
  className?: string;
  /** "auto" follows the app theme, "light" forces the white lockup. */
  tone?: 'auto' | 'light';
  alt?: string;
}

const LOGO_ALT = 'Klypa — Live & VOD Clipping Platform';

export const Logo: React.FC<LogoProps> = ({
  className = 'h-10 w-auto',
  tone = 'auto',
  alt = LOGO_ALT,
}) => {
  if (tone === 'light') {
    return (
      <img
        src="/brand/klypa-logo-white.png"
        alt={alt}
        className={`select-none object-contain ${className}`}
        draggable={false}
      />
    );
  }

  return (
    <>
      <img
        src="/brand/klypa-logo-dark.png"
        alt={alt}
        className={`klypa-logo-on-light select-none object-contain ${className}`}
        draggable={false}
      />
      <img
        src="/brand/klypa-logo-white.png"
        alt=""
        aria-hidden="true"
        className={`klypa-logo-on-dark select-none object-contain ${className}`}
        draggable={false}
      />
    </>
  );
};
