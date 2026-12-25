import React from "react";
import { act, fireEvent, render, screen } from "@testing-library/react";
import "@testing-library/jest-dom";

import ShareLikedTracksPage from "../ShareLikedTracksPage";
import apiClient from "../../utils/apiClient";

jest.mock("../../utils/apiClient", () => ({
    __esModule: true,
    default: { get: jest.fn(), post: jest.fn() },
    setCorrelationIdGetter: jest.fn()
}));
jest.mock("../../components/Footer", () => () => null);

const createPlaylist = async () => {
    fireEvent.click(screen.getByRole("button", { name: "Start" }));
    await act(async () => {
        fireEvent.click(screen.getByRole("button", { name: "Create" }));
    });
};

const waitForPoll = () => act(async () => {
    jest.advanceTimersByTime(2500);
});

describe("ShareLikedTracksPage", () => {
    beforeEach(() => {
        jest.useFakeTimers();
        window.matchMedia = (query) => ({
            matches: false,
            media: query,
            addListener: () => {},
            removeListener: () => {},
            addEventListener: () => {},
            removeEventListener: () => {}
        });
        document.cookie = "trueshuffle-auth=true";
    });

    afterEach(() => {
        jest.useRealTimers();
    });

    test("polls the new task when retrying after a failure", async () => {
        apiClient.post
            .mockResolvedValueOnce({ data: { create_liked_playlist_id: "task_1" } })
            .mockResolvedValueOnce({ data: { create_liked_playlist_id: "task_2" } });
        apiClient.get
            .mockResolvedValueOnce({ data: { state: "FAILURE", error_code: "no_tracks" } })
            .mockResolvedValueOnce({
                data: {
                    state: "SUCCESS",
                    result: { status: "success", playlist_uri: "https://open.spotify.com/playlist/1" }
                }
            });

        render(<ShareLikedTracksPage isAuth={true} />);
        await createPlaylist();
        await waitForPoll();

        fireEvent.click(screen.getByRole("button", { name: "Retry" }));
        await createPlaylist();
        await waitForPoll();

        expect(apiClient.get).toHaveBeenCalledTimes(2);
        expect(apiClient.get.mock.calls[1][0]).toMatch(/task_2$/);
        expect(screen.getByText("Your new playlist is ready in Spotify.")).toBeInTheDocument();
    });
});
