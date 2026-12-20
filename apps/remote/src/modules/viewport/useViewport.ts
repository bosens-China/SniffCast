import { useEffect, useState } from "react";

export interface ViewportInfo {
  /** Phone viewport (< 768px). */
  isMobile: boolean;
  /** Tablet viewport (768px..1023px). */
  isTablet: boolean;
  /** Touch-first viewport: phone or tablet (< 1024px). */
  isTouch: boolean;
  /** PC desktop viewport (>= 1024px). */
  isDesktop: boolean;
}

const MOBILE_QUERY = "(max-width: 767px)";
const DESKTOP_QUERY = "(min-width: 1024px)";

function buildViewport(isMobile: boolean, isDesktop: boolean): ViewportInfo {
  return {
    isMobile,
    isTablet: !isMobile && !isDesktop,
    isTouch: !isDesktop,
    isDesktop,
  };
}

function readViewport(): ViewportInfo {
  if (typeof window === "undefined") {
    return buildViewport(false, true);
  }
  return buildViewport(
    window.matchMedia(MOBILE_QUERY).matches,
    window.matchMedia(DESKTOP_QUERY).matches
  );
}

export function useViewport(): ViewportInfo {
  const [viewport, setViewport] = useState<ViewportInfo>(readViewport);

  useEffect(() => {
    if (typeof window === "undefined") return;
    const mqMobile = window.matchMedia(MOBILE_QUERY);
    const mqDesktop = window.matchMedia(DESKTOP_QUERY);
    const sync = () => setViewport(buildViewport(mqMobile.matches, mqDesktop.matches));
    sync();
    mqMobile.addEventListener("change", sync);
    mqDesktop.addEventListener("change", sync);
    return () => {
      mqMobile.removeEventListener("change", sync);
      mqDesktop.removeEventListener("change", sync);
    };
  }, []);

  return viewport;
}
