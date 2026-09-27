import axios from "axios";

import { quantizeSentiment, sentimentLabel } from "./sentiment";
import { fetchPredictFokkerPlanck, fetchPredictHjb, fetchPredictUnified, streamQuantAdvisor } from "./api";

jest.mock("axios");

describe("quantizeSentiment", () => {
    it("projects onto the 0.1 lattice inside [-1, 1]", () => {
        expect(quantizeSentiment(0.1 + 0.2)).toBe(0.3);          // 0.30000000000000004
        expect(quantizeSentiment(-0.349)).toBe(-0.3);
        expect(quantizeSentiment(-0.35)).toBe(-0.3);            // Math.round half toward +∞
        expect(quantizeSentiment(1.7)).toBe(1);
        expect(quantizeSentiment(-9)).toBe(-1);
    });

    it("maps -0, NaN, null and non-numeric input to neutral 0", () => {
        expect(Object.is(quantizeSentiment(-0.04), 0)).toBe(true);
        expect(quantizeSentiment(NaN)).toBe(0);
        expect(quantizeSentiment(null)).toBe(0);
        expect(quantizeSentiment("abc")).toBe(0);
        expect(quantizeSentiment("-0.5")).toBe(-0.5);
    });

    it("labels regimes", () => {
        expect(sentimentLabel(-0.6)).toBe("panico");
        expect(sentimentLabel(0.02)).toBe("neutro");
        expect(sentimentLabel(0.4)).toBe("esuberanza");
    });
});

describe("API encoding of sentiment_index", () => {
    beforeEach(() => {
        axios.get.mockReset();
        axios.get.mockResolvedValue({ data: { status: "ok" } });
    });

    it.each([
        ["unified", fetchPredictUnified, "/predict/unified"],
        ["fokker-planck", fetchPredictFokkerPlanck, "/predict/fokker-planck"],
        ["hjb", fetchPredictHjb, "/predict/hjb"],
    ])("%s sends a quantized sentiment_index query parameter", async (_name, fn, path) => {
        await fn("AAPL", { sentimentIndex: -0.30000000000000004 });
        const [url, cfg] = axios.get.mock.calls[0];
        expect(url.endsWith(path)).toBe(true);
        expect(cfg.params.sentiment_index).toBe(-0.3);
        // the serialized query string axios would build
        expect(new URLSearchParams(cfg.params).get("sentiment_index")).toBe("-0.3");
    });

    it("defaults to neutral when omitted", async () => {
        await fetchPredictUnified("AAPL");
        expect(axios.get.mock.calls[0][1].params.sentiment_index).toBe(0);
    });

    it("advisor stream puts sentiment_index in the JSON body", async () => {
        const fetchMock = jest.fn().mockResolvedValue({ ok: false, status: 503, text: () => Promise.resolve("") });
        global.fetch = fetchMock;
        const events = [];
        streamQuantAdvisor({ ticker: "AAPL", sentiment_index: 0.7000000000000001 }, (ev) => events.push(ev));
        await new Promise((r) => setTimeout(r, 0));
        const body = JSON.parse(fetchMock.mock.calls[0][1].body);
        expect(body.sentiment_index).toBe(0.7);
        expect(body.ticker).toBe("AAPL");
    });
});
