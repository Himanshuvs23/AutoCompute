using System.Security.Cryptography;
using System.Text;

namespace AutoComputeHelperWin;

/// <summary>
/// Sensitive-app detection, DPAPI-protected BYOK secret storage
/// (CurrentUser scope, per-account files under %LOCALAPPDATA%), and
/// Windows Hello confirmation. Secrets are never logged or echoed except
/// over the local stdio pipe to the Python controller (same machine/user).
/// </summary>
public static class SecurityService
{
    private static readonly string[] SensitiveMarkers =
    {
        "1password", "bitwarden", "lastpass", "dashlane", "keepass", "keychain", "credential",
    };

    private static readonly string[] SensitiveTitleMarkers =
    {
        "sign in to your bank", "online banking", ".env", "id_rsa", "private key",
        "checkout", "payment", "billing", "wallet",
        "keepass", "1password", "bitwarden", "lastpass",
    };

    public static bool IsSensitive(string processName, string title)
    {
        string hay = $"{processName} {title}".ToLowerInvariant();
        return SensitiveMarkers.Concat(SensitiveTitleMarkers).Any(m => hay.Contains(m));
    }

    private static string StoreDir =>
        Path.Combine(
            Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
            "AutoCompute", "byok");

    private static string PathFor(string account)
    {
        string safe = string.Concat(account.Select(c => char.IsLetterOrDigit(c) || c is '.' or '-' or '_' ? c : '_'));
        return Path.Combine(StoreDir, safe + ".dpapi");
    }

    public static bool KeychainPut(string account, string secret)
    {
        try
        {
            Directory.CreateDirectory(StoreDir);
            byte[] plain = Encoding.UTF8.GetBytes(secret);
            byte[] encrypted = ProtectedData.Protect(plain, null, DataProtectionScope.CurrentUser);
            File.WriteAllBytes(PathFor(account), encrypted);
            return true;
        }
        catch
        {
            return false;
        }
    }

    public static string? KeychainGet(string account)
    {
        try
        {
            string path = PathFor(account);
            if (!File.Exists(path)) return null;
            byte[] encrypted = File.ReadAllBytes(path);
            byte[] plain = ProtectedData.Unprotect(encrypted, null, DataProtectionScope.CurrentUser);
            return Encoding.UTF8.GetString(plain);
        }
        catch
        {
            return null;
        }
    }

    public static bool KeychainDelete(string account)
    {
        try
        {
            string path = PathFor(account);
            if (!File.Exists(path)) return false;
            File.Delete(path);
            return true;
        }
        catch
        {
            return false;
        }
    }

    public static bool ConfirmHello(string reason)
    {
        try
        {
            var verifier = Windows.Security.Credentials.UI.UserConsentVerifier.RequestAvailabilityAsync().AsTask().GetAwaiter().GetResult();
            if (verifier != Windows.Security.Credentials.UI.UserConsentVerifierAvailability.Available)
            {
                return false;
            }
            string caption = string.IsNullOrEmpty(reason) ? "AutoCompute needs your confirmation" : reason;
            var result = Windows.Security.Credentials.UI.UserConsentVerifier.RequestVerificationAsync(caption)
                .AsTask().GetAwaiter().GetResult();
            return result == Windows.Security.Credentials.UI.UserConsentVerificationResult.Verified;
        }
        catch
        {
            return false;
        }
    }
}
