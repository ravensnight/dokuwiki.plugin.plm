<?php

/**
 * PLM Authorization
 *
 * Single source of truth for the mapping from DokuWiki groups to internal
 * PLM permissions.
 *
 *   group        permissions
 *   ----------   -------------------------------
 *   plm_reader   plm_read
 *   plm_author   plm_read, plm_write
 *
 * A user without either group has no PLM permissions and receives no PLM
 * content, neither via the REST API nor via the macros.
 */
class PlmAuth {

    public const PERM_READ = 'plm_read';
    public const PERM_WRITE = 'plm_write';

    /** @var array<string, string[]> group => permissions */
    private const GROUP_PERMISSIONS = [
        'plm_reader' => [ self::PERM_READ ],
        'plm_author' => [ self::PERM_READ, self::PERM_WRITE ],
    ];

    /**
     * The PLM permissions of the current user.
     * Returns an empty array for unauthenticated users.
     */
    public static function permissions(): array
    {
        global $USERINFO;

        $groups = [];
        if (is_array($USERINFO)) {
            $groups = $USERINFO['grps'] ?? [];
        }

        $permissions = [];
        foreach (self::GROUP_PERMISSIONS as $group => $granted) {
            if (in_array($group, $groups, true)) {
                foreach ($granted as $permission) {
                    $permissions[$permission] = true;
                }
            }
        }

        return array_keys($permissions);
    }

    /**
     * Whether the current user holds the given PLM permission.
     */
    public static function has(string $permission): bool
    {
        return in_array($permission, self::permissions(), true);
    }
}
