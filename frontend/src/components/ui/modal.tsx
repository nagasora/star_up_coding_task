"use client";

import { useEffect, useRef, type MouseEvent, type ReactNode } from "react";
import { X } from "lucide-react";
import styles from "./ui.module.css";

let openDialogs: number = 0;
let previousOverflow: string = "";

/** 重なるダイアログがすべて閉じるまで背景のスクロールを止める。 */
function lockBackground(): () => void {
  if (openDialogs === 0) {
    previousOverflow = document.documentElement.style.overflow;
    document.documentElement.style.overflow = "hidden";
  }
  openDialogs += 1;
  return () => {
    openDialogs -= 1;
    if (openDialogs === 0) document.documentElement.style.overflow = previousOverflow;
  };
}

/** ネイティブダイアログの表示内容と閉じる操作。 */
type ModalProps = {
  children: ReactNode; titleId: string; onClose: () => void;
  initialFocus?: string; wide?: boolean;
};

/** ダイアログ本体の外側で起きた操作だけを背景の操作として判定する。 */
function isBackdrop(event: MouseEvent<HTMLDialogElement>): boolean {
  if (event.target !== event.currentTarget) return false;
  const bounds = event.currentTarget.getBoundingClientRect();
  return event.clientX < bounds.left || event.clientX > bounds.right || event.clientY < bounds.top || event.clientY > bounds.bottom;
}

/** モーダルのフォーカス移動と背景・Esc による終了を統一する。 */
export function Modal({ children, titleId, onClose, initialFocus, wide }: ModalProps): React.JSX.Element {
  const ref = useRef<HTMLDialogElement>(null);
  const backdropPressed = useRef(false);
  useEffect(() => {
    const dialog = ref.current;
    const previous = document.activeElement;
    if (!dialog) return;
    /** React 側で表示している間は、ネイティブの終了による状態のずれを戻す。 */
    function restoreDialog(): void { if (dialog && !dialog.open) dialog.showModal(); }
    dialog.addEventListener("close", restoreDialog);
    dialog.showModal();
    const unlock = lockBackground();
    if (initialFocus) dialog.querySelector<HTMLElement>(initialFocus)?.focus();
    return () => {
      dialog.removeEventListener("close", restoreDialog);
      dialog.close();
      unlock();
      if (previous instanceof HTMLElement && previous.isConnected) previous.focus({ preventScroll: true });
    };
  }, [initialFocus]);
  return (
    <dialog ref={ref} aria-labelledby={titleId} className={`${styles.dialog} ${wide ? styles.wide : ""}`}
      onKeyDown={(event) => {
        if (event.key !== "Escape" || event.nativeEvent.isComposing || event.keyCode === 229) return;
        event.preventDefault();
        event.stopPropagation();
        onClose();
      }}
      onCancel={(event) => { event.preventDefault(); onClose(); }}
      onPointerDown={(event) => { backdropPressed.current = isBackdrop(event); }}
      onPointerCancel={() => { backdropPressed.current = false; }}
      onClick={(event) => {
        const pressed = backdropPressed.current;
        backdropPressed.current = false;
        if (pressed && isBackdrop(event)) onClose();
      }}>
      <button type="button" className={styles.close} onClick={onClose} aria-label="閉じる"><X size={16} strokeWidth={1.5} /></button>
      {children}
    </dialog>
  );
}
