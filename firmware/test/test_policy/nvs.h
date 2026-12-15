#pragma once
// Single namespace fake. Fail exactly one selected write/commit.
#include <map>
#include <string>
#include <cstring>

using nvs_handle_t = int;
using esp_err_t = int;
enum { ESP_OK, ESP_ERR_NVS_NOT_FOUND, NVS_READONLY, NVS_READWRITE };
static std::map<std::string, std::string> store;
static int remaining;
static int nvs_open(const char*, int, int* h) { *h = 1; return ESP_OK; }
static void nvs_close(int) {}
static int nvs_get_used_entry_count(int, size_t* count) { *count = store.size(); return ESP_OK; }
static int nvs_commit(int) { return --remaining == 0; }
static int nvs_erase_all(int h) {
    if (nvs_commit(h)) return -1;
    store.clear();
    return ESP_OK;
}
static int nvs_set_str(int h, const char* key, const char* value) {
    if (nvs_commit(h)) return -1;
    store[key] = value;
    return ESP_OK;
}
static int nvs_get_str(int, const char* key, char* value, size_t* len) {
    if (!store.count(key) || store[key].size() >= *len) return -1;
    strcpy(value, store[key].c_str());
    return ESP_OK;
}
static int nvs_set_u16(int h, const char* key, uint16_t value) {
    return nvs_set_str(h, key, std::to_string(value).c_str());
}
static int nvs_get_u16(int, const char* key, uint16_t* value) {
    if (!store.count(key)) return -1;
    *value = std::stoi(store[key]);
    return ESP_OK;
}
static int nvs_set_u8(int h, const char* key, uint8_t value) { return nvs_set_u16(h, key, value); }
static int nvs_get_u8(int, const char* key, uint8_t* value) {
    if (!store.count(key)) return -1;
    *value = std::stoi(store[key]);
    return ESP_OK;
}
