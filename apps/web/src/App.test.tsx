import { render, screen } from "@testing-library/react";
import App from "./App";

describe("App skeleton", () => {
  it("renders CONVORA AI heading and labels unbuilt modules honestly", () => {
    render(<App />);
    expect(screen.getByRole("heading", { name: "CONVORA AI" })).toBeInTheDocument();
    expect(screen.getAllByText(/Not yet available/i).length).toBeGreaterThanOrEqual(2);
  });
});
