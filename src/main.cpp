#include <array>
#include <cstddef>
#include <exception>
#include <filesystem>
#include <fstream>
#include <iostream>
#include <map>
#include <optional>
#include <string>
#include <string_view>
#include <system_error>
#include <utility>
#include <vector>

namespace {
constexpr std::string_view version = ENVKEYCHECK_VERSION;
constexpr std::size_t max_file_bytes = 8U * 1024U * 1024U;
constexpr std::size_t max_diagnostics = 100U;

struct Error {
    std::optional<std::size_t> line;
    std::string_view code;
};
struct Duplicate {
    std::string key;
    std::size_t first_line;
    std::size_t line;
};
struct Scan {
    std::map<std::string, std::size_t, std::less<>> keys;
    std::vector<Error> errors;
    std::vector<Duplicate> duplicates;
    bool truncated = false;
    bool read_failed = false;

    void error(std::optional<std::size_t> line, std::string_view code) {
        if (errors.size() < max_diagnostics) {
            errors.push_back({line, code});
        } else {
            truncated = true;
        }
    }
    void assignment(std::string_view key, std::size_t line) {
        auto [entry, inserted] = keys.emplace(std::string(key), line);
        if (!inserted) {
            if (duplicates.size() < max_diagnostics) {
                duplicates.push_back({entry->first, entry->second, line});
            } else {
                truncated = true;
            }
        }
    }
};

bool space(char c) { return c == ' ' || c == '\t'; }
std::string_view trim_left(std::string_view text) {
    while (!text.empty() && space(text.front())) text.remove_prefix(1);
    return text;
}
std::string_view trim(std::string_view text) {
    text = trim_left(text);
    while (!text.empty() && space(text.back())) text.remove_suffix(1);
    return text;
}
bool alpha(char c) {
    return (c >= 'A' && c <= 'Z') || (c >= 'a' && c <= 'z') || c == '_';
}
bool valid_key(std::string_view key) {
    if (key.empty() || !alpha(key.front())) return false;
    for (char c : key) {
        if (!alpha(c) && !(c >= '0' && c <= '9')) return false;
    }
    return true;
}

// Reject overlong sequences, surrogates, stray continuation bytes and > U+10FFFF.
bool valid_utf8(std::string_view text) {
    std::size_t i = 0;
    while (i < text.size()) {
        const auto lead = static_cast<unsigned char>(text[i++]);
        if (lead <= 0x7fU) continue;
        unsigned count = 0;
        unsigned scalar = 0;
        unsigned minimum = 0;
        if (lead >= 0xc2U && lead <= 0xdfU) {
            count = 1; scalar = lead & 0x1fU; minimum = 0x80U;
        } else if (lead >= 0xe0U && lead <= 0xefU) {
            count = 2; scalar = lead & 0x0fU; minimum = 0x800U;
        } else if (lead >= 0xf0U && lead <= 0xf4U) {
            count = 3; scalar = lead & 0x07U; minimum = 0x10000U;
        } else {
            return false;
        }
        if (text.size() - i < count) return false;
        for (unsigned n = 0; n < count; ++n) {
            const auto c = static_cast<unsigned char>(text[i++]);
            if ((c & 0xc0U) != 0x80U) return false;
            scalar = (scalar << 6U) | (c & 0x3fU);
        }
        if (scalar < minimum || scalar > 0x10ffffU ||
            (scalar >= 0xd800U && scalar <= 0xdfffU)) return false;
    }
    return true;
}

bool valid_value(std::string_view value) {
    value = trim_left(value);
    if (value.empty() || (value.front() != '\'' && value.front() != '"')) return true;
    const char quote = value.front();
    for (std::size_t i = 1; i < value.size(); ++i) {
        if (quote == '"' && value[i] == '\\') {
            if (i + 1U == value.size()) return false;
            ++i;
        } else if (value[i] == quote) {
            const auto tail = trim_left(value.substr(i + 1U));
            return tail.empty() || tail.front() == '#';
        }
    }
    return false;
}

void parse_line(Scan& result, std::string_view text, std::size_t line) {
    if (!text.empty() && text.back() == '\r') text.remove_suffix(1);
    if (text.find('\0') != std::string_view::npos) {
        result.error(line, "parse_error");
        return;
    }
    text = trim_left(text);
    if (text.empty() || text.front() == '#') return;
    if (text.size() > 6U && text.substr(0, 6) == "export" && space(text[6])) {
        text = trim_left(text.substr(7));
    }
    const auto equals = text.find('=');
    if (equals == std::string_view::npos) {
        result.error(line, "parse_error");
        return;
    }
    const auto key = trim(text.substr(0, equals));
    if (!valid_key(key) || !valid_value(text.substr(equals + 1U))) {
        result.error(line, "parse_error");
        return;
    }
    result.assignment(key, line);
}

Scan scan_file(const std::filesystem::path& path) {
    Scan result;
    std::error_code ec;
    if (!std::filesystem::is_regular_file(path, ec) || ec) {
        result.read_failed = true;
        result.error(std::nullopt, "read_error");
        return result;
    }
    std::ifstream input(path, std::ios::binary);
    if (!input) {
        result.read_failed = true;
        result.error(std::nullopt, "read_error");
        return result;
    }
    std::string contents;
    std::array<char, 8192> chunk{};
    while (input) {
        input.read(chunk.data(), static_cast<std::streamsize>(chunk.size()));
        const auto count = static_cast<std::size_t>(input.gcount());
        if (count > max_file_bytes - contents.size()) {
            result.error(std::nullopt, "file_too_large");
            return result;
        }
        contents.append(chunk.data(), count);
    }
    if (input.bad() || (!input.eof() && input.fail())) {
        result.read_failed = true;
        result.error(std::nullopt, "read_error");
        return result;
    }
    std::string_view text(contents);
    if (text.starts_with("\xff\xfe") || text.starts_with("\xfe\xff") ||
        text.starts_with(std::string_view("\0\0\xfe\xff", 4)) || !valid_utf8(text)) {
        result.error(std::nullopt, "unsupported_encoding");
        return result;
    }
    if (text.starts_with("\xef\xbb\xbf")) text.remove_prefix(3);
    std::size_t line = 1;
    while (!text.empty()) {
        const auto end = text.find('\n');
        parse_line(result, text.substr(0, end), line++);
        // A rejected line may open an unsupported multiline value. Never treat
        // its continuation as new key names or include it in diagnostics.
        if (!result.errors.empty()) break;
        if (end == std::string_view::npos) break;
        text.remove_prefix(end + 1U);
    }
    return result;
}

void json_string(std::ostream& out, std::string_view value) {
    constexpr char hex[] = "0123456789abcdef";
    out << '"';
    for (const char ch : value) {
        const auto c = static_cast<unsigned char>(ch);
        if (c == '"' || c == '\\') {
            out << '\\' << ch;
        } else if (c < 0x20U) {
            out << "\\u00" << hex[c >> 4U] << hex[c & 0x0fU];
        } else {
            out << ch;
        }
    }
    out << '"';
}
void json_keys(const std::vector<std::string>& keys) {
    std::cout << '[';
    bool first = true;
    for (const auto& key : keys) {
        if (!first) std::cout << ',';
        first = false;
        json_string(std::cout, key);
    }
    std::cout << ']';
}

void print_json(const Scan& expected, const Scan& actual,
                const std::vector<std::string>& missing, const std::vector<std::string>& extra,
                bool strict, bool ok) {
    std::cout << "{\"version\":";
    json_string(std::cout, version);
    std::cout << ",\"ok\":" << (ok ? "true" : "false")
              << ",\"strict\":" << (strict ? "true" : "false") << ",\"missing\":";
    json_keys(missing);
    std::cout << ",\"extra\":";
    json_keys(extra);
    std::cout << ",\"duplicates\":[";
    bool first = true;
    const std::array<std::pair<std::string_view, const Scan*>, 2> files{{
        {"template", &expected}, {"actual", &actual}
    }};
    for (const auto& [label, scan] : files) {
        for (const auto& item : scan->duplicates) {
            if (!first) std::cout << ',';
            first = false;
            std::cout << "{\"file\":";
            json_string(std::cout, label);
            std::cout << ",\"key\":";
            json_string(std::cout, item.key);
            std::cout << ",\"first_line\":" << item.first_line
                      << ",\"line\":" << item.line << '}';
        }
    }
    std::cout << "],\"errors\":[";
    first = true;
    for (const auto& [label, scan] : files) {
        for (const auto& item : scan->errors) {
            if (!first) std::cout << ',';
            first = false;
            std::cout << "{\"file\":";
            json_string(std::cout, label);
            std::cout << ",\"line\":";
            if (item.line) std::cout << *item.line;
            else std::cout << "null";
            std::cout << ",\"code\":";
            json_string(std::cout, item.code);
            std::cout << '}';
        }
    }
    std::cout << "],\"diagnostics_truncated\":"
              << ((expected.truncated || actual.truncated) ? "true" : "false") << "}\n";
}

void print_human(const Scan& expected, const Scan& actual,
                 const std::vector<std::string>& missing, const std::vector<std::string>& extra,
                 bool strict, bool ok) {
    const std::array<std::pair<std::string_view, const Scan*>, 2> files{{
        {"template", &expected}, {"actual", &actual}
    }};
    for (const auto& [label, scan] : files) {
        for (const auto& error : scan->errors) {
            std::cout << label;
            if (error.line) std::cout << ':' << *error.line;
            std::cout << ": " << error.code << '\n';
        }
        for (const auto& duplicate : scan->duplicates) {
            std::cout << label << ':' << duplicate.line << ": duplicate " << duplicate.key
                      << " (first defined at line " << duplicate.first_line << ")\n";
        }
    }
    for (const auto& key : missing) std::cout << "Missing: " << key << '\n';
    for (const auto& key : extra) {
        std::cout << (strict ? "Extra: " : "Extra (allowed): ") << key << '\n';
    }
    if (expected.truncated || actual.truncated) {
        std::cout << "Diagnostic details capped at 100 errors and 100 duplicates per file.\n";
    }
    std::cout << (ok ? "PASS" : "FAIL") << ": " << expected.keys.size() << " template keys, "
              << actual.keys.size() << " actual keys. Assignment values are not displayed.\n";
}

constexpr std::string_view usage =
    "Usage: envkeycheck [--json] [--strict] [--] TEMPLATE ACTUAL\n"
    "Compare .env variable names without displaying assignment values.\n"
    "  --json      Write a machine-readable report to stdout.\n"
    "  --strict    Fail on extra keys as well as missing keys.\n"
    "  --help      Show help (must be used alone).\n"
    "  --version   Show version (must be used alone).\n"
    "Exit: 0=pass, 1=validation failed, 2=usage/read/runtime error.\n"
    "UTF-8 single-line assignments only; max 8 MiB per file.\n";

template <typename Char>
bool equal_option(std::basic_string_view<Char> value, std::string_view option) {
    if (value.size() != option.size()) return false;
    for (std::size_t i = 0; i < value.size(); ++i) {
        if (value[i] != static_cast<Char>(option[i])) return false;
    }
    return true;
}

template <typename Char>
int run(int argc, Char* argv[]) {
    bool json = false;
    bool strict = false;
    bool options = true;
    std::vector<std::filesystem::path> paths;
    if (argc == 2) {
        const std::basic_string_view<Char> arg(argv[1]);
        if (equal_option(arg, "--help") || equal_option(arg, "-h")) {
            std::cout << usage;
            return 0;
        }
        if (equal_option(arg, "--version")) {
            std::cout << "envkeycheck " << version << '\n';
            return 0;
        }
    }
    for (int i = 1; i < argc; ++i) {
        const std::basic_string_view<Char> arg(argv[i]);
        if (options && equal_option(arg, "--")) options = false;
        else if (options && equal_option(arg, "--json") && !json) json = true;
        else if (options && equal_option(arg, "--strict") && !strict) strict = true;
        else if (options && !arg.empty() && arg.front() == static_cast<Char>('-')) {
            std::cerr << "Invalid or repeated option.\n" << usage;
            return 2;
        } else paths.emplace_back(argv[i]);
    }
    if (paths.size() != 2U) {
        std::cerr << usage;
        return 2;
    }
    const Scan expected = scan_file(paths[0]);
    const Scan actual = scan_file(paths[1]);
    std::vector<std::string> missing;
    std::vector<std::string> extra;
    for (const auto& [key, line] : expected.keys) {
        (void)line;
        if (!actual.keys.contains(key)) missing.push_back(key);
    }
    for (const auto& [key, line] : actual.keys) {
        (void)line;
        if (!expected.keys.contains(key)) extra.push_back(key);
    }
    const bool ok = expected.errors.empty() && actual.errors.empty() &&
                    expected.duplicates.empty() && actual.duplicates.empty() &&
                    missing.empty() && (!strict || extra.empty());
    if (json) print_json(expected, actual, missing, extra, strict, ok);
    else print_human(expected, actual, missing, extra, strict, ok);
    std::cout.flush();
    if (!std::cout || expected.read_failed || actual.read_failed) return 2;
    return ok ? 0 : 1;
}
} // namespace

#ifdef _WIN32
int wmain(int argc, wchar_t* argv[]) {
#else
int main(int argc, char* argv[]) {
#endif
    try {
        return run(argc, argv);
    } catch (const std::exception&) {
        // Exception messages can contain input paths or data. Never echo them.
        std::cerr << "envkeycheck: runtime error; input data was not displayed.\n";
        return 2;
    }
}
