use glasswing_core::accent;
use std::io::Write;

#[test]
fn matches_python_accent() {
    let dir = std::env::temp_dir().join("gw-accent-test");
    std::fs::create_dir_all(&dir).unwrap();
    let p = dir.join("colors.conf");
    std::fs::File::create(&p)
        .unwrap()
        .write_all(b"color1 #c06c84\ncolor2 #6c9bc0\ncolor4 #7a6cc0\ncolor9 #202020\n")
        .unwrap();
    std::env::set_var("HOME", &dir); // no manual settings.json
    assert_eq!(accent::compute(&p), (209, 148, 165)); // same as accent.py
    assert_eq!(accent::compute(&dir.join("missing")), accent::DEFAULT);
}
