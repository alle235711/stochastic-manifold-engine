import {
    ASSET_COLUMNS, CLI_RE, assetRows, bandShareRow, cliCommand, edgeRows, featureRows, historyRows, metaView,
    nogpView, present, presentAssetColumns, sortAssets, spectrumRows,
} from "./neuralOperators";
import { NOGP_CLI, degradedNoCheckpoint, degradedNoML, okPayload, sparsePayload } from "./__fixtures__/nogpPayload";

const NO_BAD = /\bNaN\b|\bundefined\b|Infinity/;

describe("neural operators view-model", () => {
    it("extracts the training command quoted in a degraded reason", () => {
        expect(CLI_RE.test(`run \`${NOGP_CLI}\``)).toBe(true);
        expect(cliCommand(degradedNoCheckpoint().result.reason)).toBe(NOGP_CLI);
        expect(cliCommand(degradedNoML().result.reason)).toBeNull();
        expect(cliCommand(undefined)).toBeNull();
    });

    it("classifies ok, degraded and empty payloads", () => {
        expect(nogpView(okPayload())).toMatchObject({ status: "ok", reason: null, cli: null });
        const d = nogpView(degradedNoCheckpoint());
        expect(d).toMatchObject({ status: "degraded", cli: NOGP_CLI });
        expect(d.symbols).toHaveLength(6);
        expect(d.caveats.length).toBeGreaterThan(0);
        expect(nogpView(degradedNoML())).toMatchObject({ status: "degraded", cli: null });
        expect(nogpView(null)).toMatchObject({ status: "empty", warnings: [], caveats: [] });
    });

    it("reads meta, covariance and spectral gap without inventing values", () => {
        const m = metaView(okPayload().result);
        expect(m).toMatchObject({ nAssets: 6, nSeeds: 5, spectralGap: 0.31, effectiveRank: 3.6, evaluated: true, inSample: false });
        const s = metaView(sparsePayload().result);
        expect(s.spectralGap).toBeNull();
        expect(s.effectiveRank).toBeNull();
        expect(s.evaluated).toBeNull();
        expect(metaView(null).nAssets).toBeNull();
    });

    it("reshapes the spectrum and the history, keeping the last date", () => {
        const res = okPayload().result;
        expect(spectrumRows(res).map((r) => r.k)).toEqual([1, 2, 3, 4, 5, 6]);
        expect(spectrumRows(res)[1].lambda).toBe(0.31);
        const h = historyRows(res);
        expect(h).toHaveLength(63);
        expect(h[10].low).toBeNull();
        expect(h[10].rest).toBeNull();
        expect(h[0].rest).toBeCloseTo(1 - h[0].low, 12);
        const sub = historyRows(res, 20);
        expect(sub.length).toBeLessThanOrEqual(22);
        expect(sub[sub.length - 1].date).toBe(res.spectrum.history.dates[62]);
        expect(historyRows(sparsePayload().result)).toEqual([]);
    });

    it("returns the last-date band shares or null", () => {
        expect(bandShareRow(okPayload().result)).toMatchObject({ low: 0.62, mid: 0.25, high: 0.13 });
        expect(bandShareRow(sparsePayload().result)).toBeNull();
    });

    it("keeps only the per-asset columns present and sorts with nulls last", () => {
        const rows = assetRows(okPayload().result);
        expect(rows).toHaveLength(6);
        expect(presentAssetColumns(rows).map((c) => c.key)).toEqual(ASSET_COLUMNS.map((c) => c.key));
        const byGranger = sortAssets(rows, "granger_out_share");
        expect(byGranger[0].ticker).toBe("AAA");
        expect(byGranger[byGranger.length - 1].ticker).toBe("FFF");          // null last
        expect(sortAssets(rows, "nope")).toBe(rows);
        const sparse = assetRows(sparsePayload().result);
        expect(presentAssetColumns(sparse).map((c) => c.key)).toEqual(["sigma"]);
    });

    it("exposes the Granger edges and the nogp.v1 features as given", () => {
        const e = edgeRows(okPayload().result);
        expect(e).toHaveLength(2);
        expect(e[0]).toMatchObject({ source: "AAA", target: "BBB", q: 0.012, effect: 0.034, attribution: 0.21 });
        expect(e[1].attribution).toBeNull();
        expect(edgeRows(sparsePayload().result)).toEqual([]);
        const f = featureRows(okPayload().result);
        expect(f.find((r) => r.name === "nogp_intraday_mahalanobis_p")).toMatchObject({ value: null, status: "unavailable" });
        expect(featureRows(sparsePayload().result)).toEqual([]);
    });

    it("declares the views the payload cannot feed", () => {
        const p = present(okPayload().result);
        expect(p).toMatchObject({ spectrum: true, history: true, bands: true, assets: true, directions: true });
        expect(p).toMatchObject({ adjacency: false, kernelField: false, evalReport: false });
        expect(present(sparsePayload().result)).toMatchObject({ history: false, bands: false, directions: false });
    });

    it("never produces NaN, undefined or Infinity", () => {
        for (const p of [okPayload(), sparsePayload(), degradedNoCheckpoint(), degradedNoML()]) {
            const r = p.result;
            const all = [nogpView(p), metaView(r), spectrumRows(r), historyRows(r), bandShareRow(r),
                assetRows(r), edgeRows(r), featureRows(r), present(r)];
            expect(JSON.stringify(all)).not.toMatch(NO_BAD);
            all.forEach((x) => expect(x).not.toBeUndefined());
        }
    });
});
