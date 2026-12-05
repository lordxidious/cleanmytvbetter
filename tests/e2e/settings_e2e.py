"""Settings: switches and choices are saved, and survive the app being opened again."""
import sys

from e2e_common import check, main, session, text


def test():
    with session() as (app, page):
        page.click("[data-nav='settings']")
        page.wait_for_selector("#p-settings.on")
        page.wait_for_function("document.querySelector('#t-models').textContent !== ''")
        check(text(page, "#t-models") == "2 Models", "Models Covered: " + text(page, "#t-models"))
        page.select_option("#t-ai", "local")
        page.wait_for_selector("#t-model", state="visible")
        page.fill("#t-model", "qwen3")
        page.locator("#t-model").dispatch_event("change")
        page.locator("[data-set='notify']").click()
        page.select_option("#t-when", "Friday 21:00")
        page.wait_for_timeout(500)
        page.reload()
        page.wait_for_selector("#p-setup.on")
        page.click("[data-nav='settings']")
        check(page.input_value("#t-ai") == "local", "AI Helper did not stay Local Model")
        check(page.input_value("#t-model") == "qwen3", "the Ollama model was not saved")
        check(page.input_value("#t-when") == "Friday 21:00", "Weekly Check time was not saved")
        check("on" not in page.get_attribute("[data-set='notify']", "class").split(), "Notify Me did not stay off")


if __name__ == "__main__":
    sys.exit(main(test))
