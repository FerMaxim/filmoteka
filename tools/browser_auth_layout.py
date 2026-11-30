def assert_primary_button_centered(button):
    button.wait_for(state="visible")
    delta = button.evaluate(
        """button => {
            const text = document.createRange();
            text.selectNodeContents(button);
            const label = text.getBoundingClientRect();
            const box = button.getBoundingClientRect();
            if (!label.width || !label.height) throw new Error('Button has no label');
            return [
                Math.abs(label.x + label.width / 2 - box.x - box.width / 2),
                Math.abs(label.y + label.height / 2 - box.y - box.height / 2)
            ];
        }"""
    )
    assert max(delta) <= 2.5, delta
