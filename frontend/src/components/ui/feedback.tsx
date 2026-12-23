import styles from "./ui.module.css";

/** 失敗の説明と再試行を表示する。 */
export function ErrorMessage({ error, retry }: { error: Error; retry?: () => void }): React.JSX.Element {
  return <div className={styles.error} role="alert"><p>{error.message}</p>{retry && <button type="button" onClick={retry}>再試行する</button>}</div>;
}

/** 静止した記事行で取得待ちを伝える。 */
export function LoadingRows(): React.JSX.Element {
  return <div role="status" aria-label="記事を読み込み中"><span className="srOnly">記事を読み込み中</span>{[0, 1, 2, 3].map((row) => <div key={row} className={styles.skeleton} aria-hidden="true"><span /><div><span /><span /><span /></div></div>)}</div>;
}
