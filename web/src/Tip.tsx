/** Hover tip bubble — portal + fixed position so Results scroll/overflow can't clip it. */

import {
  useEffect,
  useId,
  useLayoutEffect,
  useRef,
  useState,
  type ReactNode,
} from "react";
import { createPortal } from "react-dom";

type Coords = { top: number; left: number; place: "above" | "below" };

export function Tip({ text }: { text: string }) {
  const [open, setOpen] = useState(false);
  const [coords, setCoords] = useState<Coords | null>(null);
  const rootRef = useRef<HTMLSpanElement | null>(null);
  const tipId = useId();
  const closeTimer = useRef<number | null>(null);

  const clearCloseTimer = () => {
    if (closeTimer.current != null) {
      window.clearTimeout(closeTimer.current);
      closeTimer.current = null;
    }
  };

  const show = () => {
    clearCloseTimer();
    setOpen(true);
  };

  const hideSoon = () => {
    clearCloseTimer();
    // Short delay so moving between ? and bubble (if needed) doesn't flicker.
    closeTimer.current = window.setTimeout(() => setOpen(false), 80);
  };

  useEffect(() => () => clearCloseTimer(), []);

  useLayoutEffect(() => {
    if (!open || !rootRef.current) {
      setCoords(null);
      return;
    }
    const place = () => {
      const anchor = rootRef.current?.getBoundingClientRect();
      if (!anchor) return;
      const gap = 8;
      const preferBelow = anchor.top < 120;
      const top = preferBelow ? anchor.bottom + gap : anchor.top - gap;
      setCoords({
        top,
        left: anchor.left + anchor.width / 2,
        place: preferBelow ? "below" : "above",
      });
    };
    place();
    window.addEventListener("resize", place);
    window.addEventListener("scroll", place, true);
    return () => {
      window.removeEventListener("resize", place);
      window.removeEventListener("scroll", place, true);
    };
  }, [open, text]);

  return (
    <>
      <span
        ref={rootRef}
        className={`tip${open ? " tip-open" : ""}`}
        tabIndex={0}
        aria-label={text}
        aria-describedby={open ? tipId : undefined}
        onMouseEnter={show}
        onMouseLeave={hideSoon}
        onFocus={show}
        onBlur={hideSoon}
      >
        ?
      </span>
      {open &&
        coords &&
        createPortal(
          <span
            className={`tip-bubble tip-bubble-portal tip-bubble-${coords.place}`}
            role="tooltip"
            id={tipId}
            style={{
              top: coords.top,
              left: coords.left,
              transform:
                coords.place === "below"
                  ? "translate(-50%, 0)"
                  : "translate(-50%, -100%)",
            }}
          >
            {text}
          </span>,
          document.body,
        )}
    </>
  );
}

export function LabelWithTip({
  children,
  tip,
}: {
  children: ReactNode;
  tip: string;
}) {
  return (
    <span className="label-with-tip">
      {children}
      <Tip text={tip} />
    </span>
  );
}
