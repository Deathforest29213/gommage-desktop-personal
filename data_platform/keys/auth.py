from pyside_query.query_client.keys import Key, k


class UserInfoKey:
    @staticmethod
    def me() -> Key:
        return k("UserInfo", "me")
