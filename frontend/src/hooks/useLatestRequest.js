import { useCallback, useEffect, useRef, useState } from "react";

/** Human-readable message from an axios / FastAPI error. */
export function errorMessage(err) {
    const detail = err?.response?.data?.detail;
    if (Array.isArray(detail)) {
        return detail.map((d) => d?.msg || JSON.stringify(d)).join("; ");
    }
    if (typeof detail === "string" && detail) return detail;
    return err?.message || "Errore di caricamento";
}

/**
 * Run `request()` on mount and whenever `deps` change; only the newest
 * request may update the state (a slower, older response is ignored).
 * Returns { data, loading, error, reload }.
 */
export function useLatestRequest(request, deps) {
    const [state, setState] = useState({ data: null, loading: false, error: null });
    const seq = useRef(0);

    const run = useCallback(async () => {
        const id = ++seq.current;
        setState((s) => ({ ...s, loading: true, error: null }));
        try {
            const res = await request();
            if (id === seq.current) setState({ data: res, loading: false, error: null });
        } catch (err) {
            if (id === seq.current) {
                setState((s) => ({ data: s.data, loading: false, error: errorMessage(err) }));
            }
        }
    // `deps` is the caller's explicit dependency list for `request`
    // eslint-disable-next-line react-hooks/exhaustive-deps
    }, deps);

    useEffect(() => {
        run();
    }, [run]);

    return { ...state, reload: run };
}

export default useLatestRequest;
